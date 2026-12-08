"""DramaGenAI audio engine: Kokoro + Qwen3-TTS behind the same /v1/audio/speech API as vLLM-Omni.

Runs in its own venv (engines/audio/.venv, Python 3.10: Kokoro has no 3.13 wheels, Qwen3-TTS pins
transformers 4.57). The app's runtime starts it in local and Claude mode (port 8190) and installs it on the
first start (provision.py). One Qwen3-TTS model is on the GPU at a time; POST /free unloads it (the app
calls it before ComfyUI work).

POST /v1/audio/speech  {model, input, voice?, speed?, task_type?, instructions?, ref_audio?, ref_text?,
                        language?, seed?}  -> audio/wav
  model "kokoro"                        voice = Kokoro voice (af_heart, bm_daniel, …)
  model "qwen3-tts-voicedesign"         instructions = voice description (task_type VoiceDesign)
  model "qwen3-tts-base"                ref_audio (data URL / path) + ref_text: clone (task_type Base)
GET /health, GET /v1/models, POST /free
"""
from __future__ import annotations

import argparse
import base64
import gc
import hashlib
import io
import tempfile
import threading
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

QWEN = {"qwen3-tts-voicedesign": "Qwen3-TTS-12Hz-1.7B-VoiceDesign", "qwen3-tts-base": "Qwen3-TTS-12Hz-1.7B-Base"}
KOKORO_SR = 24000

app = FastAPI(title="DramaGenAI audio engine")
MODELS_DIR = Path(".")
_lock = threading.Lock()          # one generation at a time (one GPU)
_qwen: dict = {}                  # name -> loaded Qwen3TTSModel (at most one)
_kokoro: dict = {}                # lang -> KPipeline
_prompts: dict = {}               # ref hash -> voice_clone_prompt (reused across lines)


class Speech(BaseModel):
    model: str = "kokoro"
    input: str
    voice: Optional[str] = None
    speed: float = 1.0
    task_type: Optional[str] = None
    instructions: Optional[str] = None
    ref_audio: Optional[str] = None
    ref_text: Optional[str] = None
    language: str = "English"
    seed: Optional[int] = None


def _free_qwen() -> None:
    _qwen.clear()
    _prompts.clear()
    gc.collect()
    try:
        import torch
        torch.cuda.empty_cache()
    except Exception:
        pass


def _qwen_model(name: str):
    if name in _qwen:
        return _qwen[name]
    _free_qwen()  # 12 GB card: never two at once
    import torch
    from qwen_tts import Qwen3TTSModel
    path = MODELS_DIR / QWEN[name]
    if not (path / "model.safetensors").is_file():
        raise HTTPException(503, f"{QWEN[name]} isn't installed yet")
    cuda = torch.cuda.is_available()
    _qwen[name] = Qwen3TTSModel.from_pretrained(str(path), device_map="cuda:0" if cuda else "cpu",
                                                dtype=torch.bfloat16 if cuda else torch.float32,
                                                attn_implementation="sdpa")
    return _qwen[name]


def _kokoro_say(text: str, voice: str, speed: float) -> tuple[np.ndarray, int]:
    lang = "b" if voice.startswith("b") else "a"
    if lang not in _kokoro:
        from kokoro import KPipeline
        _kokoro[lang] = KPipeline(lang_code=lang, repo_id="hexgrad/Kokoro-82M", device="cpu")
    chunks = [a for _, _, a in _kokoro[lang](text, voice=voice, speed=speed)]
    audio = np.concatenate([np.asarray(c) for c in chunks]) if chunks else np.zeros(KOKORO_SR // 2, "float32")
    return audio, KOKORO_SR


def _ref_audio(ref: str) -> tuple[np.ndarray, int]:
    """data:audio/wav;base64,… or a local path -> (samples, rate)."""
    if ref.startswith("data:"):
        raw = base64.b64decode(ref.split(",", 1)[1])
        data, sr = sf.read(io.BytesIO(raw), dtype="float32")
    else:
        data, sr = sf.read(ref.removeprefix("file://"), dtype="float32")
    if data.ndim > 1:
        data = data.mean(axis=1)
    return data, sr


def _stretch(audio: np.ndarray, sr: int, speed: float) -> np.ndarray:
    if abs(speed - 1.0) < 0.02:
        return audio
    import librosa
    return librosa.effects.time_stretch(audio.astype("float32"), rate=speed)


def _max_tokens(text: str) -> int:
    """12 Hz codec: ~12 steps per second of speech. Allow ~2.5 words/s plus slack so a run-on generation
    (no end token) stops instead of rambling for minutes."""
    return int(12 * (len(text.split()) / 2.0 + 6))


def _speak(req: Speech) -> tuple[np.ndarray, int]:
    if req.model == "kokoro":
        return _kokoro_say(req.input, req.voice or "af_heart", req.speed)
    if req.model not in QWEN:
        raise HTTPException(400, f"unknown model {req.model!r}; use kokoro, {', '.join(QWEN)}")
    if req.seed is not None:
        import torch
        torch.manual_seed(req.seed % 2**31)
    m = _qwen_model(req.model)
    if req.model == "qwen3-tts-voicedesign":
        if not req.instructions:
            raise HTTPException(400, "VoiceDesign needs `instructions` (the voice description)")
        wavs, sr = m.generate_voice_design(text=req.input, language=req.language, instruct=req.instructions,
                                           max_new_tokens=_max_tokens(req.input))
    else:
        if not req.ref_audio:
            raise HTTPException(400, "Base (clone) needs `ref_audio` and `ref_text`")
        key = hashlib.sha1((req.ref_audio[:4096] + str(len(req.ref_audio)) + (req.ref_text or "")).encode()).hexdigest()
        if key not in _prompts:
            _prompts[key] = m.create_voice_clone_prompt(ref_audio=_ref_audio(req.ref_audio), ref_text=req.ref_text,
                                                        x_vector_only_mode=not req.ref_text)
        wavs, sr = m.generate_voice_clone(text=req.input, language=req.language, voice_clone_prompt=_prompts[key],
                                          max_new_tokens=_max_tokens(req.input))
    return _stretch(np.asarray(wavs[0], dtype="float32"), sr, req.speed), sr


@app.post("/v1/audio/speech")
def speech(req: Speech):
    if not req.input.strip():
        raise HTTPException(400, "empty input")
    with _lock:
        audio, sr = _speak(req)
    buf = io.BytesIO()
    sf.write(buf, audio, sr, format="WAV")
    return Response(buf.getvalue(), media_type="audio/wav")


@app.get("/health")
def health():
    return {"ok": True, "loaded": list(_qwen), "models": {k: (MODELS_DIR / v / "model.safetensors").is_file()
                                                           for k, v in QWEN.items()}}


@app.get("/v1/models")
def models():
    ids = ["kokoro"] + [k for k, v in QWEN.items() if (MODELS_DIR / v / "model.safetensors").is_file()]
    return {"data": [{"id": i} for i in ids]}


@app.post("/free")
def free():
    with _lock:
        _free_qwen()
    return {"ok": True}


def main() -> None:
    global MODELS_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8190)
    ap.add_argument("--models", default=str(Path(tempfile.gettempdir())))
    a = ap.parse_args()
    MODELS_DIR = Path(a.models)
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
