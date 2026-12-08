# PyInstaller spec: the desktop backend as a folder app (dist-backend/dramagen-backend/), bundled into the
# Tauri installer as a resource. Includes the built UI (frontend/dist), LLM prompts and ffmpeg/ffprobe.
# Kokoro/torch are left out (local-mode voices need the source install; server mode uses the server's TTS).
#   pyinstaller --noconfirm --distpath dist-backend --workpath build-backend scripts/backend.spec
# ffmpeg: FFMPEG_DIR, else the folder of the ffmpeg on PATH.
import os
import shutil
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

root = Path(SPECPATH).parent
ffdir = Path(os.environ.get("FFMPEG_DIR") or Path(shutil.which("ffmpeg") or "").parent)
for tool in ("ffmpeg.exe", "ffprobe.exe"):
    if not (ffdir / tool).is_file():
        raise SystemExit(f"{tool} not found in {ffdir}; set FFMPEG_DIR")
if not (root / "frontend" / "dist" / "index.html").is_file():
    raise SystemExit("build the UI first: cd frontend; npm run build")

a = Analysis(
    [str(root / "backend" / "run_desktop.py")],
    pathex=[str(root / "backend")],
    datas=[(str(root / "backend" / "app" / "prompts" / "*.md"), "app/prompts"),
           (str(root / "frontend" / "dist"), "frontend"),
           (str(root / "engines" / "audio_server.py"), "engines")],  # runs in the audio engine's own venv
    binaries=[(str(ffdir / "ffmpeg.exe"), "bin"), (str(ffdir / "ffprobe.exe"), "bin")],
    hiddenimports=collect_submodules("app") + collect_submodules("uvicorn") + ["multipart", "soundfile"],
    excludes=["kokoro", "torch", "spacy", "misaki", "transformers", "tkinter", "matplotlib", "PIL"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="dramagen-backend", console=False,
          icon=str(root / "desktop" / "src-tauri" / "icons" / "icon.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="dramagen-backend")
