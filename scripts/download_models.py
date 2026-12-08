"""Download the ComfyUI models DramaGenAI needs (the app's startup check does the same; this is the CLI).

Run with the ComfyUI venv:  D:\\ComfyUI\\venv\\Scripts\\python.exe scripts\\download_models.py
Re-running skips files that already exist.
"""
import os
import shutil
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")  # Xet transfers stalled at 0 bytes on this PC; plain HTTPS is reliable
os.environ.setdefault("HF_HOME", r"D:\ComfyUI\.hf_cache")


def _hf_token():
    """HF_TOKEN from the process env, falling back to the Windows User/Machine env."""
    token = os.environ.get("HF_TOKEN")
    if token or sys.platform != "win32":
        return token
    import winreg
    for root, key in ((winreg.HKEY_CURRENT_USER, r"Environment"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
        try:
            with winreg.OpenKey(root, key) as k:
                return winreg.QueryValueEx(k, "HF_TOKEN")[0]
        except OSError:
            continue
    return None


HF_TOKEN = _hf_token()

from huggingface_hub import hf_hub_download  # noqa: E402

MODELS_DIR = Path(os.environ.get("COMFY_MODELS", r"D:\ComfyUI\models"))
STAGING = MODELS_DIR / "_staging"

# The lists live in backend/app/models_manifest.py (the app's startup check installs the same files).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.models_manifest import GROUPS  # noqa: E402  (data only: no app imports)


def _hf(keys):
    return [(i[1], i[2], i[3], i[4]) for k in keys for i in GROUPS[k].items if i[0] == "hf"]


MODELS = _hf(["sdxl", "wan5b"])
# Optional sets:  python scripts/download_models.py wan14b ltx23 qwenedit vace music foley
EXTRA = {k: _hf([k]) for k, g in GROUPS.items() if k not in ("sdxl", "wan5b") and _hf([k])}


def main() -> int:
    failed = []
    print("HF token:", "found" if HF_TOKEN else "MISSING (unauthenticated)")
    wanted = list(MODELS)
    for name in sys.argv[1:]:
        if name not in EXTRA:
            print(f"unknown set {name!r}; choose from {list(EXTRA)}")
            return 2
        wanted += EXTRA[name]
    for repo, src, sub, name in wanted:
        dest = MODELS_DIR / sub / name
        if dest.exists():
            print(f"[skip] {sub}/{name}")
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        print(f"[get ] {repo}/{src} -> {sub}/{name}", flush=True)
        for attempt in range(1, 31):  # the connection here drops DNS now and then; partial files resume
            try:
                staged = hf_hub_download(repo_id=repo, filename=src, local_dir=STAGING, token=HF_TOKEN)
                shutil.move(staged, dest)
                print(f"[done] {sub}/{name}", flush=True)
                break
            except Exception as exc:
                print(f"[retry {attempt}] {repo}/{src}: {str(exc)[:200]}", flush=True)
                time.sleep(min(60, 5 * attempt))
        else:
            print(f"[FAIL] {repo}/{src}", flush=True)
            failed.append(f"{repo}/{src}")
    if failed:
        print("Failed:", *failed, sep="\n  ")
        return 1
    print("All models present.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
