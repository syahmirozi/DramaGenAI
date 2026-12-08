import os
import sys
from pathlib import Path


def _load_hf_token() -> None:
    """Hugging Face downloads (Kokoro voices) use this PC's HF_TOKEN, which may only be set machine-wide."""
    if os.environ.get("HF_TOKEN") or sys.platform != "win32":
        return
    import winreg
    for root, key in ((winreg.HKEY_CURRENT_USER, r"Environment"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
        try:
            with winreg.OpenKey(root, key) as k:
                os.environ["HF_TOKEN"] = winreg.QueryValueEx(k, "HF_TOKEN")[0]
                return
        except OSError:
            continue


_load_hf_token()

FROZEN = getattr(sys, "frozen", False)   # packaged desktop app (PyInstaller backend inside the installer)
if FROZEN:  # read-only app files in the bundle (%LOCALAPPDATA%\DramaGenAI: replaced on update/uninstall)
    APP_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    BUNDLE_DIR = APP_DIR
    FRONTEND_DIR = BUNDLE_DIR / "frontend"
    DEFAULT_HOME = Path.home() / "DramaGenAI"
else:
    APP_DIR = Path(__file__).resolve().parents[2]
    BUNDLE_DIR = APP_DIR
    FRONTEND_DIR = APP_DIR / "frontend" / "dist"
    DEFAULT_HOME = APP_DIR

# The data folder holds everything the app makes: data/ (settings, metrics), logs/, projects/, engines/.
# The user picks it (Settings / startup screen); the choice lives in a tiny pointer file at a fixed place,
# so it can sit on any drive. DRAMAGEN_HOME (env) wins, e.g. for tests.
HOME_POINTER = Path(os.environ.get("APPDATA", Path.home())) / "DramaGenAI" / "home.json"


def _pointer_home() -> "Path | None":
    try:
        import json
        home = json.loads(HOME_POINTER.read_text(encoding="utf-8")).get("home")
        return Path(home) if home else None
    except (OSError, ValueError, AttributeError):
        return None


ROOT = Path(os.environ.get("DRAMAGEN_HOME") or _pointer_home() or DEFAULT_HOME)
PROJECTS_DIR = Path(os.environ.get("DRAMA_PROJECTS_DIR", ROOT / "projects"))
DATA_DIR = Path(os.environ.get("DRAMA_DATA_DIR", ROOT / "data"))      # settings.json, metrics.jsonl
LOGS_DIR = ROOT / "logs"                                               # api, ollama, comfyui logs
ENGINES_DIR = ROOT / "engines"                                         # audio engine venv + voice models

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
SCRIPT_MODEL = os.environ.get("DRAMA_SCRIPT_MODEL", "qwen2.5:14b-instruct-q4_K_M")
VISION_MODEL = os.environ.get("DRAMA_VISION_MODEL", "qwen2.5vl:7b")

COMFY_URL = os.environ.get("COMFY_URL", "http://127.0.0.1:8188")
COMFY_MODELS_DIR = Path(os.environ.get("COMFY_MODELS", r"D:\ComfyUI\models"))

# Local engines the desktop app starts in local mode (runtime.py); paths are editable in Settings
OLLAMA_EXE = Path(os.environ.get("OLLAMA_EXE", Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"))
COMFY_DIR = Path(os.environ.get("COMFY_DIR", r"D:\ComfyUI"))
COMFY_PYTHON = Path(os.environ.get("COMFY_PYTHON", COMFY_DIR / "venv" / "Scripts" / "python.exe"))
APP_PORT = int(os.environ.get("DRAMA_PORT", 8000))

# Server mode images (vLLM-Omni /v1/images): WIDTHxHEIGHT per kind (multiples of 32)
SERVER_SIZES = {"face": "1024x1024", "body": "768x1344", "keyframe": "768x1344", "plate": "768x1344",
                "cover": "768x1344"}

# Wan 2.2 clip settings (tuned for an RTX 3060 12 GB; see PLAN.md benchmarks)
CLIP_W, CLIP_H = 480, 864
CLIP_FPS = 24
CLIP_STEPS = int(os.environ.get("DRAMA_CLIP_STEPS", 12))           # 20 = slightly cleaner, ~1.8x slower
CLIP_DTYPE = os.environ.get("DRAMA_CLIP_DTYPE", "fp8_e4m3fn")      # "default" = fp16 weights
CLIP_MAX_S = float(os.environ.get("DRAMA_CLIP_MAX_S", 3.0))  # longer shots get slowed/held at assembly

# LTX-2.3 final clip size (stage 1 renders at half, then x2 latent upscale)
LTX_W, LTX_H = 576, 1024
LTX_UPSCALE = True

# Keyframe QC (qwen2.5vl): regenerate below this score, at most this many extra tries
QC_MIN_SCORE = 6
QC_RETRIES = 2
PANEL_RETRIES = 2       # immediate re-rolls when the pixel check sees stacked panels (no VLM needed)
KF_REF_START = 0.3      # IPAdapter joins after the text has set the composition (0 = repeated faces)

# Final video
OUT_W, OUT_H, OUT_FPS = 1080, 1920, 24

# Shot timing: Wan clips are short, so shots stay in this range.
SHOT_MIN_S = 2.0
SHOT_MAX_S = 6.0
WORDS_PER_SECOND = 2.6  # Kokoro speaking rate, roughly

# Kokoro voices (American/British English) assigned to characters by gender.
VOICES = {
    "female": ["af_heart", "af_bella", "af_nicole", "af_sarah", "bf_emma", "af_sky"],
    "male": ["am_michael", "am_adam", "am_fenrir", "bm_george", "am_puck", "bm_lewis"],
}
NARRATOR_VOICE = "bm_daniel"   # in neither list, so the narrator never sounds like a character
