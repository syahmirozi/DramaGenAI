"""Online image-to-video models (fal.ai, Replicate) with the same contract as the local ComfyUI ones:
keyframe + motion prompt in, MP4 out.

fal.ai is the main aggregator (Seedance, Kling, Veo, Hailuo, Wan … behind one key). Replicate works the
same way for models hosted there. Keys live in data/settings.json or the env (FAL_KEY,
REPLICATE_API_TOKEN) and only ever go into request headers, never URLs or logs.
More models can be added in Settings (custom_video_models) without code.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import subprocess
import time
from pathlib import Path
from typing import Awaitable, Callable, Optional

import httpx

from . import settings_store
from .pipeline.assemble import find_tool
from .schemas import CloudVideoModel

log = logging.getLogger(__name__)

FAL_QUEUE = "https://queue.fal.run"
FAL_REST = "https://rest.fal.ai"            # storage uploads (same flow as the official fal-client)
REPLICATE_API = "https://api.replicate.com/v1"
POLL_S = 5.0
TIMEOUT_S = 1800

# Prices are fal list prices (2026-10) for the settings below; only used for estimates and the budget cap.
CATALOG: list[CloudVideoModel] = [
    CloudVideoModel(key="fal_seedance2", label="Seedance 2.0", provider="fal",
                    endpoint="bytedance/seedance-2.0/image-to-video", durations=list(range(4, 16)),
                    extra={"resolution": "720p", "aspect_ratio": "9:16", "generate_audio": True},
                    usd_per_s=0.30, audio=True, hint="ByteDance, 720p, with sound"),
    CloudVideoModel(key="fal_kling3", label="Kling 3.0 Pro", provider="fal",
                    endpoint="fal-ai/kling-video/v3/pro/image-to-video", image_field="start_image_url",
                    durations=list(range(3, 16)), negative_field="negative_prompt",
                    extra={"generate_audio": False}, usd_per_s=0.112, hint="Kuaishou, strong acting"),
    CloudVideoModel(key="fal_kling25", label="Kling 2.5 Turbo Pro", provider="fal",
                    endpoint="fal-ai/kling-video/v2.5-turbo/pro/image-to-video", durations=[5, 10],
                    negative_field="negative_prompt", usd_per_s=0.07, hint="Kuaishou, cheaper"),
    CloudVideoModel(key="fal_veo31fast", label="Veo 3.1 Fast", provider="fal",
                    endpoint="fal-ai/veo3.1/fast/image-to-video", durations=[4, 6, 8], duration_fmt="{s}s",
                    negative_field="negative_prompt", seed_field="seed",
                    extra={"aspect_ratio": "9:16", "resolution": "720p", "generate_audio": False},
                    usd_per_s=0.10, hint="Google, 720p"),
    CloudVideoModel(key="fal_hailuo02", label="Hailuo 02", provider="fal",
                    endpoint="fal-ai/minimax/hailuo-02/standard/image-to-video", durations=[6, 10],
                    extra={"resolution": "768P", "prompt_optimizer": False}, usd_per_s=0.045,
                    hint="MiniMax, cheapest"),
    # scene mode: one clip per scene, characters from their sheets, dialogue spoken with lip-sync
    CloudVideoModel(key="fal_kling3_scene", label="Kling 3.0 Pro · scenes", provider="fal",
                    endpoint="fal-ai/kling-video/v3/pro/image-to-video", image_field="start_image_url",
                    durations=list(range(3, 16)), negative_field="negative_prompt",
                    extra={"generate_audio": True, "shot_type": "customize"}, usd_per_s=0.168, audio=True,
                    scene_adapter="kling3", hint="whole scene per clip, sheets as refs, lip-synced dialogue"),
    CloudVideoModel(key="fal_seedance2_scene", label="Seedance 2.0 · scenes", provider="fal",
                    endpoint="bytedance/seedance-2.0/reference-to-video", image_field="image_urls",
                    durations=list(range(4, 16)),
                    extra={"resolution": "720p", "aspect_ratio": "9:16", "generate_audio": True},
                    usd_per_s=0.30, audio=True, scene_adapter="seedance2_ref",
                    hint="whole scene per clip, up to 9 reference images, lip-synced dialogue"),
]


class CloudError(RuntimeError):
    pass


def models(s: Optional[settings_store.Settings] = None) -> dict[str, CloudVideoModel]:
    """Built-ins plus the user's custom models (a custom key replaces a built-in one)."""
    s = s or settings_store.load()
    return {m.key: m for m in [*CATALOG, *s.custom_video_models]}


def pick_duration(m: CloudVideoModel, want_s: float) -> int:
    """Shortest length the API accepts that covers the shot (assembly trims the rest)."""
    ok = sorted(m.durations)
    return next((d for d in ok if d >= want_s), ok[-1])


def estimate_usd(m: CloudVideoModel, want_s: float) -> float:
    return round(m.usd_per_s * pick_duration(m, want_s), 3)


def require_key(m: CloudVideoModel, s: Optional[settings_store.Settings] = None) -> str:
    key = (s or settings_store.load()).cloud_key(m.provider)
    if not key:
        name = "fal.ai API key" if m.provider == "fal" else "Replicate API token"
        raise ValueError(f"{m.label} needs a {name}; add it in Settings")
    return key


def jpeg_bytes(path: Path) -> bytes:
    """Image as JPEG (~250 KB instead of a 1.5 MB PNG)."""
    return subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", str(path), "-q:v", "3", "-f", "image2pipe",
                           "-vcodec", "mjpeg", "-"], capture_output=True, check=True).stdout


def image_data_uri(path: Path) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes(path)).decode()


async def fal_upload(c: httpx.AsyncClient, key: str, data: bytes, name: str) -> str:
    """Upload to fal storage; returns a URL the model can fetch."""
    r = await c.post(f"{FAL_REST}/storage/upload/initiate?storage_type=gcs",
                     json={"file_name": name, "content_type": "image/jpeg"},
                     headers={"Authorization": f"Key {key}", "Accept": "application/json"})
    if r.status_code >= 400:
        raise CloudError(f"fal upload rejected: {_error(r)}")
    d = r.json()
    put = await c.put(d["upload_url"], content=data, headers={"Content-Type": "image/jpeg"})
    if put.status_code >= 400:
        raise CloudError(f"fal upload failed: {_error(put)}")
    return d["file_url"]


async def image_ref(c: httpx.AsyncClient, provider: str, key: str, path: Path) -> str:
    """A URL for a local image: fal storage for fal (data URIs are meant for tiny files), else a data URI."""
    data = jpeg_bytes(path)
    if provider == "fal":
        try:
            return await fal_upload(c, key, data, path.stem + ".jpg")
        except (CloudError, httpx.HTTPError, KeyError, ValueError) as exc:
            log.warning("fal upload of %s failed, sending inline: %s", path.name, exc)
    return "data:image/jpeg;base64," + base64.b64encode(data).decode()


def build_input(m: CloudVideoModel, image_uri: str, prompt: str, negative: str, duration: int,
                seed: Optional[int]) -> dict:
    data = {"prompt": prompt, m.image_field: image_uri, **m.extra}
    if m.duration_field:
        data[m.duration_field] = duration if m.duration_fmt == "int" else m.duration_fmt.format(s=duration)
    if m.negative_field and negative:
        data[m.negative_field] = negative
    if m.seed_field and seed is not None:
        data[m.seed_field] = seed % 2**31
    return data


def _error(r: httpx.Response) -> str:
    try:
        d = r.json()
        msg = d.get("detail") or d.get("error") or d
    except ValueError:
        msg = r.text
    return f"HTTP {r.status_code}: {str(msg)[:600]}"


def find_video_url(out) -> Optional[str]:
    """Pull the MP4 URL out of a provider result ({video: {url}}, a bare URL, a list of either …)."""
    if isinstance(out, str):
        return out if out.startswith("http") else None
    if isinstance(out, list):
        return next((u for u in map(find_video_url, out) if u), None)
    if isinstance(out, dict):
        for k in ("video", "videos", "output", "url"):
            if k in out and (u := find_video_url(out[k])):
                return u
    return None


Tick = Optional[Callable[[float], Awaitable[None]]]


async def _poll(c: httpx.AsyncClient, t0: float, on_tick: Tick, status: str) -> None:
    if time.monotonic() - t0 > TIMEOUT_S:
        raise CloudError(f"timed out after {TIMEOUT_S}s (last status {status})")
    if on_tick:
        await on_tick(time.monotonic() - t0)
    await asyncio.sleep(POLL_S)


async def _run_fal(c: httpx.AsyncClient, m: CloudVideoModel, data: dict, key: str, on_tick: Tick) -> str:
    h = {"Authorization": f"Key {key}"}
    r = await c.post(f"{FAL_QUEUE}/{m.endpoint}", json=data, headers=h)
    if r.status_code >= 400:
        raise CloudError(f"{m.label} rejected the request: {_error(r)}")
    sub, t0 = r.json(), time.monotonic()
    try:
        while True:
            st = (await c.get(sub["status_url"], headers=h)).json()
            if st.get("status") == "COMPLETED":
                break
            await _poll(c, t0, on_tick, st.get("status", "?"))
    except asyncio.CancelledError:  # job cancelled in the UI: stop paying for it too
        try:
            await c.put(sub["cancel_url"], headers=h)
        except httpx.HTTPError:
            pass
        raise
    if st.get("error"):
        raise CloudError(f"{m.label} failed: {str(st['error'])[:600]}")
    r = await c.get(sub["response_url"], headers=h)
    if r.status_code >= 400:
        raise CloudError(f"{m.label} failed: {_error(r)}")
    url = find_video_url(r.json())
    if not url:
        raise CloudError(f"{m.label}: no video in the result {str(r.json())[:300]}")
    return url


async def _run_replicate(c: httpx.AsyncClient, m: CloudVideoModel, data: dict, key: str, on_tick: Tick) -> str:
    h = {"Authorization": f"Bearer {key}"}
    r = await c.post(f"{REPLICATE_API}/models/{m.endpoint}/predictions", json={"input": data}, headers=h)
    if r.status_code >= 400:
        raise CloudError(f"{m.label} rejected the request: {_error(r)}")
    p, t0 = r.json(), time.monotonic()
    try:
        while p.get("status") not in ("succeeded", "failed", "canceled"):
            await _poll(c, t0, on_tick, p.get("status", "?"))
            p = (await c.get(p["urls"]["get"], headers=h)).json()
    except asyncio.CancelledError:
        try:
            await c.post(p["urls"]["cancel"], headers=h)
        except (httpx.HTTPError, KeyError):
            pass
        raise
    if p["status"] != "succeeded":
        raise CloudError(f"{m.label} {p['status']}: {str(p.get('error'))[:600]}")
    url = find_video_url(p.get("output"))
    if not url:
        raise CloudError(f"{m.label}: no video in the output {str(p.get('output'))[:300]}")
    return url


async def submit(c: httpx.AsyncClient, m: CloudVideoModel, data: dict, key: str, dest: Path,
                 on_tick: Tick = None) -> None:
    """Run a request on the model's provider and save the resulting MP4 at `dest`."""
    run = _run_fal if m.provider == "fal" else _run_replicate
    url = await run(c, m, data, key, on_tick)
    dest.parent.mkdir(parents=True, exist_ok=True)
    async with c.stream("GET", url, timeout=300) as r:
        r.raise_for_status()
        with dest.open("wb") as f:
            async for chunk in r.aiter_bytes():
                f.write(chunk)


async def render(m: CloudVideoModel, image: Path, prompt: str, negative: str, want_s: float, dest: Path,
                 *, seed: Optional[int] = None, on_tick: Tick = None) -> dict:
    """Animate `image` with a cloud model and save the MP4 at `dest`. Returns timing/cost info."""
    key = require_key(m)
    duration = pick_duration(m, want_s)
    t0 = time.monotonic()
    async with httpx.AsyncClient(timeout=120) as c:
        data = build_input(m, await image_ref(c, m.provider, key, image), prompt, negative, duration, seed)
        await submit(c, m, data, key, dest, on_tick)
    return {"seed": seed, "duration": duration, "usd": estimate_usd(m, want_s), "provider": m.provider,
            "seconds": round(time.monotonic() - t0, 1)}
