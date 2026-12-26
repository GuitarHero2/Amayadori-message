"""Managed local NLLB-200 CTranslate2 sidecar (downloads INT8 model on demand, loopback only)."""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path
from typing import Any

import httpx

from amayadori_messages.config import Settings

logger = logging.getLogger("amayadori_messages.nllb")

NLLB_MODELS: dict[str, dict[str, str]] = {
    "600m-int8": {
        "repo": "JustFrederik/nllb-200-distilled-600M-ct2-int8",
        "label": "NLLB-200 Distilled 600M (INT8 · fast)",
    },
    "1.3b-int8": {
        "repo": "JustFrederik/nllb-200-distilled-1.3B-ct2-int8",
        "label": "NLLB-200 Distilled 1.3B (INT8 · higher quality)",
    },
}
_MODEL_FILES = ("config.json", "model.bin", "sentencepiece.bpe.model", "shared_vocabulary.txt")


class NLLBSidecar:
    """Supervises scripts/nllb_server.py inside .venv-libretranslate (reusing CTranslate2 + SentencePiece)."""

    def __init__(
        self,
        settings: Settings,
        *,
        host: str = "127.0.0.1",
        port: int = 5051,
    ) -> None:
        self.settings = settings
        self.host = host
        self.port = port
        self.base_url = f"http://{host}:{port}"
        self.models_root = settings.resolved_data_dir / "nllb"
        self.venv_python = (
            settings.project_root / ".venv-libretranslate" / "Scripts" / "python.exe"
            if sys.platform == "win32"
            else settings.project_root / ".venv-libretranslate" / "bin" / "python"
        )
        self.server_script = settings.project_root / "scripts" / "nllb_server.py"
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._status = "stopped"
        self._active_variant = "600m-int8"
        self._active_device = "auto"
        self._cuda_info: dict[str, Any] | None = None
        self._last_error: str | None = None
        self._download_progress: float = 0.0
        self._download_file: str = ""
        self._logs: deque[str] = deque(maxlen=30)
        self._download_thread: threading.Thread | None = None

    def model_dir(self, variant: str) -> Path:
        return self.models_root / variant

    def is_env_ready(self) -> bool:
        return self.venv_python.exists() and self.server_script.exists()

    def is_model_downloaded(self, variant: str) -> bool:
        d = self.model_dir(variant)
        return all((d / fname).exists() and (d / fname).stat().st_size > 0 for fname in _MODEL_FILES)

    def is_healthy(self, timeout: float = 0.8) -> bool:
        try:
            r = httpx.get(f"{self.base_url}/health", timeout=timeout)
            return r.status_code == 200
        except Exception:
            return False

    def detect_cuda(self) -> dict[str, Any]:
        if self._cuda_info is not None:
            return self._cuda_info
        if not self.is_env_ready():
            self._cuda_info = {"cuda_available": False, "cuda_device_count": 0, "cuda_note": "env missing"}
            return self._cuda_info
        try:
            res = subprocess.run(
                [
                    str(self.venv_python),
                    "-c",
                    (
                        "import json, ctranslate2; "
                        "n = ctranslate2.get_cuda_device_count(); "
                        "print(json.dumps({'count': int(n)}))"
                    ),
                ],
                capture_output=True,
                text=True,
                timeout=8.0,
                creationflags=(subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0),
            )
            if res.returncode == 0 and res.stdout.strip():
                import json as _json
                count = int(_json.loads(res.stdout.strip().splitlines()[-1]).get("count", 0))
                self._cuda_info = {
                    "cuda_available": count > 0,
                    "cuda_device_count": count,
                    "cuda_note": (
                        f"{count} CUDA / ROCm GPU(s) detected"
                        if count > 0
                        else "No CUDA / ROCm GPU detected (CPU INT8)"
                    ),
                }
            else:
                self._cuda_info = {
                    "cuda_available": False,
                    "cuda_device_count": 0,
                    "cuda_note": "CPU INT8 (CUDA / ROCm unavailable)",
                }
        except Exception:
            self._cuda_info = {
                "cuda_available": False,
                "cuda_device_count": 0,
                "cuda_note": "CPU INT8 (CUDA / ROCm probe skipped)",
            }
        return self._cuda_info

    def status(self) -> dict[str, Any]:
        proc_alive = self._proc is not None and self._proc.poll() is None
        health_data: dict[str, Any] = {}
        healthy = False
        if proc_alive or self._status == "running":
            try:
                r = httpx.get(f"{self.base_url}/health", timeout=0.6)
                if r.status_code == 200:
                    healthy = True
                    health_data = r.json()
            except Exception:
                pass
        if healthy:
            state = "running"
        elif not self.is_env_ready():
            state = "not_installed"
        elif self._status == "downloading":
            state = "downloading"
        elif proc_alive:
            state = "starting"
        elif self._status == "error":
            state = "error"
        else:
            state = "stopped"

        cuda = self.detect_cuda()
        return {
            "env_ready": self.is_env_ready(),
            "state": state,
            "active_variant": health_data.get("model") or self._active_variant,
            "device": self._active_device,
            "running_device": health_data.get("device"),
            "running_compute_type": health_data.get("compute_type"),
            "cuda_available": cuda["cuda_available"],
            "cuda_device_count": cuda["cuda_device_count"],
            "cuda_note": cuda["cuda_note"],
            "variants": {
                k: {**v, "downloaded": self.is_model_downloaded(k)}
                for k, v in NLLB_MODELS.items()
            },
            "base_url": self.base_url,
            "download_progress": round(self._download_progress, 1),
            "download_file": self._download_file,
            "last_error": self._last_error if state == "error" else None,
            "recent_logs": list(self._logs)[-6:],
        }

    def _download_model(self, variant: str) -> None:
        repo = NLLB_MODELS[variant]["repo"]
        target_dir = self.model_dir(variant)
        target_dir.mkdir(parents=True, exist_ok=True)
        total_expected = 0
        sizes: dict[str, int] = {}
        try:
            meta = httpx.get(f"https://huggingface.co/api/models/{repo}?blobs=true", timeout=15.0)
            meta.raise_for_status()
            for sib in meta.json().get("siblings") or []:
                fn = sib.get("rfilename")
                if fn in _MODEL_FILES:
                    sizes[fn] = int(sib.get("size") or 0)
            total_expected = sum(sizes.values()) or 1
        except Exception:
            total_expected = 1

        downloaded_total = 0
        with httpx.Client(follow_redirects=True, timeout=60.0) as client:
            for fname in _MODEL_FILES:
                dest = target_dir / fname
                if dest.exists() and dest.stat().st_size > 0 and (not sizes.get(fname) or dest.stat().st_size == sizes[fname]):
                    downloaded_total += dest.stat().st_size
                    continue
                self._download_file = fname
                url = f"https://huggingface.co/{repo}/resolve/main/{fname}"
                tmp = dest.with_suffix(dest.suffix + ".part")
                with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    with tmp.open("wb") as fh:
                        for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                            fh.write(chunk)
                            downloaded_total += len(chunk)
                            self._download_progress = min(99.5, (downloaded_total / total_expected) * 100.0)
                tmp.replace(dest)
        self._download_progress = 100.0
        self._download_file = ""

    def _capture_output(self, proc: subprocess.Popen[str]) -> None:
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                s = line.rstrip()
                if s:
                    self._logs.append(s)
                    if "ready on" in s:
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

    def _spawn(self, variant: str, device: str = "auto") -> None:
        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        cmd = [
            str(self.venv_python),
            str(self.server_script),
            "--model-dir", str(self.model_dir(variant)),
            "--model-name", variant,
            "--host", self.host,
            "--port", str(self.port),
            "--device", device if device in {"auto", "cpu", "cuda"} else "auto",
        ]
        self._status = "starting"
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
        threading.Thread(target=self._capture_output, args=(self._proc,), daemon=True, name="nllb-log-reader").start()

    def start(self, variant: str = "600m-int8", device: str = "auto") -> dict[str, Any]:
        var = variant if variant in NLLB_MODELS else "600m-int8"
        dev = device if device in {"auto", "cpu", "cuda"} else "auto"
        with self._lock:
            if not self.is_env_ready():
                self._status = "not_installed"
                raise FileNotFoundError(
                    "CTranslate2 environment (.venv-libretranslate) not found. Run scripts\\setup_libretranslate.ps1 first."
                )
            if (
                self._proc is not None
                and self._proc.poll() is None
                and self._active_variant == var
                and self._active_device == dev
            ):
                return self.status()
            if self._status == "downloading":
                return self.status()
            # Stop previous variant/device if switching
            if self._proc is not None and self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=4.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                self._proc = None

            self._active_variant = var
            self._active_device = dev
            self._last_error = None
            self._logs.clear()

            if self.is_model_downloaded(var):
                self._spawn(var, dev)
                return self.status()

            self._status = "downloading"
            self._download_progress = 0.0

            def _dl_then_start() -> None:
                try:
                    self._download_model(var)
                    with self._lock:
                        self._spawn(var, dev)
                except Exception as exc:
                    logger.warning("NLLB download/start failed: %s", exc)
                    with self._lock:
                        self._status = "error"
                        self._last_error = str(exc)

            self._download_thread = threading.Thread(target=_dl_then_start, daemon=True, name="nllb-downloader")
            self._download_thread.start()

        return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            proc = self._proc
            if proc is None:
                if self._status != "downloading":
                    self._status = "stopped"
                return self.status()
            self._status = "stopping"
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2.0)
            self._proc = None
            self._status = "stopped"
        return self.status()
