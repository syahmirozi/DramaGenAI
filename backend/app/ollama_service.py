"""Run the local Ollama service only while a setting uses it.

When scripts and keyframe checks both run elsewhere (an inference server or OpenAI), DramaGen-Ollama is
stopped and set to start manually, so it holds no RAM/VRAM idle. Switching either back to local sets it
to start automatically again and starts it. Applied when Settings change and when the API starts (so a
reboot keeps the choice).

Windows only, through sc.exe: the API service runs as LocalSystem (Servy), which may control services.
Without that right (API started by hand) the error names the admin script that does the same.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from typing import Optional

from . import llm as llm_choice, settings_store

log = logging.getLogger(__name__)

SERVICE = os.environ.get("DRAMA_OLLAMA_SERVICE", "DramaGen-Ollama")
ADMIN_HINT = r"in an Administrator PowerShell: scripts\set_ollama_service.ps1 -Mode {mode}"
OK_CODES = {0, 1056, 1062}  # 1056 = already running, 1062 = not started


def _sc(*args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["sc.exe", *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, str(exc)
    return p.returncode, (p.stdout + p.stderr).strip()


def state() -> Optional[str]:
    """'running', 'stopped', 'stop_pending' … or None (no such service, or not Windows)."""
    if sys.platform != "win32":
        return None
    code, out = _sc("query", SERVICE)
    m = re.search(r"STATE\s*:\s*\d+\s+(\w+)", out) if code == 0 else None
    return m.group(1).lower() if m else None


def status(s: Optional[settings_store.Settings] = None) -> dict:
    s = s or settings_store.load()
    st = state()
    return {"needed": llm_choice.ollama_needed(s), "service": SERVICE if st else None, "state": st}


def apply(s: Optional[settings_store.Settings] = None) -> dict:
    """Start or stop the service to match the settings. Returns status() plus an error, if any."""
    s = s or settings_store.load()
    out = {**status(s), "error": None}
    if out["state"] is None:  # not a service here (tray app, other OS, dev box): leave it alone
        return out
    if out["needed"]:
        steps = [("config", SERVICE, "start=", "auto")] + ([] if out["state"] == "running" else [("start", SERVICE)])
    else:
        steps = ([] if out["state"] == "stopped" else [("stop", SERVICE)]) + [("config", SERVICE, "start=", "demand")]
    for args in steps:
        code, text = _sc(*args)
        if code not in OK_CODES:
            hint = ADMIN_HINT.format(mode="Auto" if out["needed"] else "Off")
            out["error"] = f"sc {args[0]} {SERVICE} failed ({code}): {text[-200:]}. Run {hint}"
            log.warning(out["error"])
            break
    else:
        log.info("Ollama service %s (%s)", "started" if out["needed"] else "stopped", "in use" if out["needed"] else "not used")
    out["state"] = state()
    return out
