"""Standalone loopback NLLB-200 CTranslate2 translation server (runs inside .venv-libretranslate).

Uses only stdlib http.server + ctranslate2 + sentencepiece (zero PyTorch required).
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import ctranslate2
import sentencepiece as spm

NLLB_CODES: dict[str, str] = {
    "en": "eng_Latn",
    "es": "spa_Latn",
    "sv": "swe_Latn",
    "ja": "jpn_Jpan",
    "fr": "fra_Latn",
    "de": "deu_Latn",
    "it": "ita_Latn",
    "pt": "por_Latn",
    "ko": "kor_Hang",
    "zh": "zho_Hans",
}

_JP_RANGES = (
    (0x3040, 0x30FF),
    (0x4E00, 0x9FFF),
)
_KO_RANGE = (0xAC00, 0xD7AF)


def _guess_source_lang(text: str) -> str:
    """Lightweight script + stopword hint when source == 'auto'."""
    sample = (text or "")[:1000]
    jp = sum(1 for c in sample if any(lo <= ord(c) <= hi for lo, hi in _JP_RANGES))
    ko = sum(1 for c in sample if _KO_RANGE[0] <= ord(c) <= _KO_RANGE[1])
    if ko >= 3:
        return "ko"
    if jp >= 3:
        has_kana = any(0x3040 <= ord(c) <= 0x30FF for c in sample)
        return "ja" if has_kana else "zh"
    low = sample.lower()
    if any(ch in low for ch in ("¿", "¡", "ñ", "á", "é", "í", "ó", "ú")):
        return "es"
    if any(ch in low for ch in ("å", "ä", "ö")):
        return "sv"
    words = set(low.split())
    if words & {"el", "la", "de", "que", "para", "hola", "con", "tu", "está", "gracias"}:
        return "es"
    if words & {"och", "att", "för", "tack", "hej", "med", "som", "till", "på", "är"}:
        return "sv"
    if words & {"bonjour", "merci", "pour", "avec", "les", "des", "dans"}:
        return "fr"
    if words & {"der", "die", "das", "und", "für", "danke", "hallo", "mit"}:
        return "de"
    return "en"


def _resolve_device_and_compute(req_device: str, req_compute: str) -> tuple[str, str, str]:
    """Select (device, compute_type, note) with safe fallback to CPU INT8 when CUDA isn't usable."""
    cuda_count = 0
    cuda_err = ""
    try:
        cuda_count = int(ctranslate2.get_cuda_device_count())
    except Exception as exc:
        cuda_err = str(exc)

    if req_device == "cpu":
        ct = "int8" if req_compute == "auto" else req_compute
        return "cpu", ct, "cpu selected"

    want_cuda = req_device in {"auto", "cuda"}
    if want_cuda and cuda_count > 0:
        try:
            supported = set(ctranslate2.get_supported_compute_types("cuda"))
            if req_compute != "auto" and req_compute in supported:
                return "cuda", req_compute, f"cuda ({cuda_count} device)"
            for cand in ("int8_float16", "float16", "int8", "float32"):
                if cand in supported:
                    return "cuda", cand, f"cuda ({cuda_count} device)"
        except Exception as exc:
            cuda_err = str(exc)

    note = "cpu fallback" if req_device == "cuda" else "no cuda gpu"
    if cuda_err:
        note += f": {cuda_err[:80]}"
    ct = "int8" if req_compute == "auto" else req_compute
    return "cpu", ct, note


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--model-name", default="600m-int8")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5051)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    parser.add_argument("--compute-type", default="auto", choices=["auto", "int8", "int8_float16", "float16", "float32"])
    args = parser.parse_args()

    model_dir = Path(args.model_dir)
    sp = spm.SentencePieceProcessor()
    sp.Load(str(model_dir / "sentencepiece.bpe.model"))

    device, compute_type, device_note = _resolve_device_and_compute(args.device, args.compute_type)
    try:
        translator = ctranslate2.Translator(
            str(model_dir),
            device=device,
            compute_type=compute_type,
            inter_threads=1,
            intra_threads=max(1, args.threads),
        )
    except Exception as exc:
        if device == "cuda":
            print(f"CUDA init failed ({exc}); falling back to CPU INT8.", flush=True)
            device, compute_type, device_note = "cpu", "int8", f"cpu fallback: {str(exc)[:80]}"
            translator = ctranslate2.Translator(
                str(model_dir),
                device="cpu",
                compute_type="int8",
                inter_threads=1,
                intra_threads=max(1, args.threads),
            )
        else:
            raise

    lock = threading.Lock()
    print(f"NLLB-200 ({args.model_name}) ready on http://{args.host}:{args.port} [{device}/{compute_type}]", flush=True)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *a) -> None:
            return

        def _send_json(self, code: int, payload: dict) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "model": args.model_name,
                        "device": device,
                        "compute_type": compute_type,
                        "device_note": device_note,
                        "ready": True,
                        "languages": list(NLLB_CODES.keys()),
                    },
                )
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path not in {"/translate_batch", "/translate"}:
                self._send_json(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception as exc:
                self._send_json(400, {"error": f"bad json: {exc}"})
                return

            if self.path == "/translate":
                texts = [str(body.get("q") or "")]
            else:
                texts = [str(t) for t in (body.get("texts") or [])]

            src_req = str(body.get("source") or "auto").lower()
            tgt_req = str(body.get("target") or "en").lower()
            tgt_code = NLLB_CODES.get(tgt_req)
            if not tgt_code:
                self._send_json(400, {"error": f"unsupported target: {tgt_req}"})
                return

            if not texts:
                self._send_json(200, {"translations": []})
                return

            src_guess = _guess_source_lang(" ".join(texts[:8])) if src_req == "auto" else src_req
            src_code = NLLB_CODES.get(src_guess, "eng_Latn")

            if src_code == tgt_code:
                if self.path == "/translate":
                    self._send_json(200, {"translatedText": texts[0], "detectedSource": src_guess})
                else:
                    self._send_json(200, {"translations": texts, "detectedSource": src_guess})
                return

            tokenized = []
            for t in texts:
                pieces = sp.Encode(t[:2000], out_type=str)
                tokenized.append([src_code] + pieces + ["</s>"])

            target_prefixes = [[tgt_code] for _ in tokenized]
            with lock:
                results = translator.translate_batch(
                    tokenized,
                    target_prefix=target_prefixes,
                    beam_size=2,
                    max_decoding_length=512,
                    batch_type="examples",
                    max_batch_size=16,
                )

            outputs = []
            for res in results:
                hyp = res.hypotheses[0]
                if hyp and hyp[0] == tgt_code:
                    hyp = hyp[1:]
                outputs.append(sp.Decode(hyp))

            if self.path == "/translate":
                self._send_json(200, {"translatedText": outputs[0], "detectedSource": src_guess})
            else:
                self._send_json(200, {"translations": outputs, "detectedSource": src_guess})

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
