"""Phase 0 smoke test: Kokoro TTS. Run with backend\\.venv\\Scripts\\python.exe"""
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro import KPipeline

OUT = Path(__file__).resolve().parent.parent / "projects" / "_smoke"
OUT.mkdir(parents=True, exist_ok=True)

pipe = KPipeline(lang_code="a")  # American English
lines = {
    "af_heart": "You said you would come back. I waited three years.",
    "am_michael": "I know. And I am sorry. But I am here now.",
}
for voice, text in lines.items():
    audio = np.concatenate([a for _, _, a in pipe(text, voice=voice)])
    path = OUT / f"tts_{voice}.wav"
    sf.write(path, audio, 24000)
    print(f"{voice}: {len(audio) / 24000:.1f}s -> {path}")
