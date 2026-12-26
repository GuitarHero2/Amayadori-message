"""Managed local LibreTranslate sidecar process running in an isolated .venv-libretranslate."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import httpx

from amayadori_messages.config import Settings

logger = logging.getLogger("amayadori_messages.libretranslate")

DEFAULT_LOAD_ONLY = "en,es,sv,ja"


class LibreTranslateSidecar:
    """Supervises a loopback-only LibreTranslate server alongside Amayadori-messages.

    Kept in its own virtualenv (.venv-libretranslate) so Flask/Argos/torch dependencies
    never collide with the main FastAPI server environment.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        host: str = "127.0.0.1",
        port: int = 5000,
    ) -> None:
        self.settings = settings
        self.host = host
        self.port = port
        self.base_url = f"http://{host}:{port}"
        self.venv_dir = settings.project_root / ".venv-libretranslate"
        self.models_dir = settings.resolved_data_dir / "libretranslate"
        self.log_path = settings.resolved_data_dir / "logs" / "libretranslate.log"
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._logs: deque[str] = deque(maxlen=40)
        self._status = "stopped"
        self._last_error: str | None = None
        self._started_at: float | None = None
        self._load_only = DEFAULT_LOAD_ONLY
        self._reader_thread: threading.Thread | None = None

    @property
    def executable(self) -> Path:
        if sys.platform == "win32":
            return self.venv_dir / "Scripts" / "libretranslate.exe"
        return self.venv_dir / "bin" / "libretranslate"

    def is_installed(self) -> bool:
        return self.executable.exists()

    def is_healthy(self, timeout: float = 1.2) -> bool:
        try:
            r = httpx.get(f"{self.base_url}/languages", timeout=timeout)
            return r.status_code == 200
        except Exception:
            return False

    def loaded_languages(self, timeout: float = 1.5) -> list[str]:
        try:
            r = httpx.get(f"{self.base_url}/languages", timeout=timeout)
            if r.status_code != 200:
                return []
            return [str(item.get("code")) for item in r.json() if item.get("code")]
        except Exception:
            return []

    def _capture_output(self, proc: subprocess.Popen[str]) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self.log_path.open("a", encoding="utf-8", errors="replace") as lf:
                assert proc.stdout is not None
                for line in proc.stdout:
                    stripped = line.rstrip()
                    if not stripped:
                        continue
                    self._logs.append(stripped)
                    lf.write(stripped + "\n")
                    lf.flush()
                    if "Running on" in stripped or "Serving on" in stripped:
                        self._status = "running"
        except Exception:
            pass
        finally:
            code = proc.poll()
            with self._lock:
                if self._proc is proc:
                    if code not in (None, 0):
                        self._status = "error"
                        self._last_error = f"Exited with code {code}"
                    elif self._status != "stopping":
                        self._status = "stopped"

    def status(self) -> dict[str, Any]:
        installed = self.is_installed()
        proc_alive = self._proc is not None and self._proc.poll() is None
        healthy = self.is_healthy(timeout=0.8) if (proc_alive or self._status == "running") else self.is_healthy(timeout=0.4)
        langs = self.loaded_languages(timeout=0.8) if healthy else []

        if healthy:
            state = "running"
        elif not installed:
            state = "not_installed"
        elif proc_alive:
            state = "starting"
        elif self._status == "error":
            state = "error"
        else:
            state = "stopped"

        return {
            "installed": installed,
            "state": state,
            "managed_by_app": proc_alive,
            "base_url": self.base_url,
            "load_only": self._load_only,
            "languages": langs,
            "last_error": self._last_error if state == "error" else None,
            "recent_logs": list(self._logs)[-8:],
            "uptime_seconds": int(time.monotonic() - self._started_at) if (proc_alive and self._started_at) else 0,
        }

    def start(self, load_only: str = DEFAULT_LOAD_ONLY) -> dict[str, Any]:
        with self._lock:
            if not self.is_installed():
                self._status = "not_installed"
                raise FileNotFoundError(
                    "LibreTranslate is not installed yet. Run scripts\\setup_libretranslate.ps1 first."
                )
            if self._proc is not None and self._proc.poll() is None:
                return self.status()
            if self.is_healthy(timeout=0.6):
                # External LibreTranslate instance already serving on the same port.
                self._status = "running"
                return self.status()

            clean_langs = ",".join(
                part.strip().lower()
                for part in (load_only or DEFAULT_LOAD_ONLY).split(",")
                if part.strip().isalpha() and 2 <= len(part.strip()) <= 5
            ) or DEFAULT_LOAD_ONLY
            self._load_only = clean_langs
            self.models_dir.mkdir(parents=True, exist_ok=True)
            self._logs.clear()
            self._last_error = None
            self._status = "starting"
            self._started_at = time.monotonic()

            env = os.environ.copy()
            # Store downloaded Argos Translate models inside Amayadori's data directory.
            env["XDG_DATA_HOME"] = str(self.models_dir / "data")
            env["XDG_CACHE_HOME"] = str(self.models_dir / "cache")
            env["PYTHONUTF8"] = "1"
            env["LT_DISABLE_WEB_UI"] = "true"
            env["LT_DISABLE_FILES_TRANSLATION"] = "true"

            cmd = [
                str(self.executable),
                "--host", self.host,
                "--port", str(self.port),
                "--load-only", clean_langs,
                "--disable-web-ui",
                "--disable-files-translation",
            ]
            logger.info("Starting LibreTranslate sidecar: %s", " ".join(cmd))
            creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                creationflags=creationflags,
            )
            self._reader_thread = threading.Thread(
                target=self._capture_output,
                args=(self._proc,),
                daemon=True,
                name="libretranslate-log-reader",
            )
            self._reader_thread.start()

        return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            proc = self._proc
            if proc is None:
                self._status = "stopped"
                return self.status()
            self._status = "stopping"
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=6.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3.0)
            self._proc = None
            self._started_at = None
            self._status = "stopped"
        return self.status()
