"""Remote image-to-video models with the same contract as the local ComfyUI ones:
keyframe + motion prompt in, MP4 out.

- fal.ai is the main aggregator (Seedance, Kling, Veo, Hailuo, Wan … behind one key). Replicate works the
  same way for models hosted there. Keys live in data/settings.json or the env (FAL_KEY,
  REPLICATE_API_TOKEN) and only ever go into request headers, never URLs or logs.
- provider "server": the user's own vLLM-Omni servers (e.g. DGX Sparks), OpenAI-style /v1/videos with
  multipart uploads. Video models enabled on a server in Settings become modes here (server_models);
  the same model on several servers renders clips in parallel (run_pool). Free, so no budget check.
More models can be added in Settings (custom_video_models) without code.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional, Union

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
SERVER_TIMEOUT_S = 7200   # own servers queue jobs; a 15 s H3 scene clip can take ~20 min on one DGX Spark
H3_SIZE = "768x1344"      # MiniMax H3 needs a 768 px short edge; 9:16-ish, multiples of 32
H3_RE = re.compile(r"(^|[^a-z0-9])(fast)?h3([^a-z0-9]|$)")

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


def _slug(model_id: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", model_id.rsplit("/", 1)[-1].lower()).strip("_")[:28] or "model"


def server_models(s: settings_store.Settings) -> list[CloudVideoModel]:
    """Video modes for the models enabled on inference servers. One model id on several servers = one
    mode whose clips are spread over all of them."""
    pools: dict[str, list[str]] = {}
    for srv in s.servers:
        for mid in srv.video_models:
            pools.setdefault(mid, []).append(srv.id)
    out = []
    for mid, ids in pools.items():
        name, where = mid.rsplit("/", 1)[-1], " + ".join(s.server(i).label for i in ids)
        key = "srv_" + _slug(mid)
        if H3_RE.search(mid.lower()):  # MiniMax H3 / FastH3 Omni: video with sound
            base = dict(provider="server", endpoint=mid, servers=ids, image_field="input_references",
                        durations=list(range(4, 16)), duration_field="seconds", seed_field="seed", audio=True,
                        extra={"size": H3_SIZE, "extra_params": {"task": "ref2va"}})
            if "omni" in mid.lower():  # FastH3 Omni serves Ref2VA only: the keyframe is a reference
                out.append(CloudVideoModel(key=key, label=f"{name} · {where}", **base,
                                           prompt_prefix="Same people, outfits and place as Picture 1, filmed as a "
                                                         "live shot from that framing.",
                                           hint="your server · keyframe as reference, with sound"))
                out.append(CloudVideoModel(key=key + "_scene", label=f"{name} · scenes · {where}", **base,
                                           scene_adapter="h3_ref", max_scene_s=15,
                                           hint="your server · whole scene per clip, sheets as refs, spoken dialogue"))
            else:  # base H3 as served here loads the FL2VA partition (fl2va/t2va): the keyframe is the first
                # frame. The size must be sent: without it the server renders landscape (live test 2026-12-08).
                first = {**base, "image_field": "input_reference",
                         "extra": {"size": H3_SIZE, "extra_params": {"task": "fl2va"}}}
                out.append(CloudVideoModel(key=key, label=f"{name} · {where}", **first,
                                           hint="your server · starts on the keyframe, with sound"))
                out.append(CloudVideoModel(key=key + "_scene", label=f"{name} · scenes · {where}", **first,
                                           scene_adapter="h3_ref", max_scene_s=15,
                                           hint="your server · whole scene per clip from its first keyframe, spoken dialogue"))
        else:  # other vLLM-Omni image-to-video models (Wan, LTX …): keyframe as the first frame
            out.append(CloudVideoModel(key=key, label=f"{name} · {where}", provider="server", endpoint=mid,
                                       servers=ids, image_field="input_reference", durations=list(range(2, 11)),
                                       duration_field="seconds", seed_field="seed", negative_field="negative_prompt",
                                       extra={"size": "720x1280"}, hint="your server · image to video"))
    return out


def models(s: Optional[settings_store.Settings] = None) -> dict[str, CloudVideoModel]:
    """Built-ins, models on the user's inference servers, then custom models (a custom key replaces the others)."""
    s = s or settings_store.load()
    return {m.key: m for m in [*CATALOG, *server_models(s), *s.custom_video_models]}


def server_pool(m: CloudVideoModel, s: Optional[settings_store.Settings] = None) -> list[settings_store.InferenceServer]:
    """The configured servers a 'server' model runs on (missing ones are skipped)."""
    s = s or settings_store.load()
    return [srv for i in m.servers if (srv := s.server(i))]


def workers(m: CloudVideoModel, s: Optional[settings_store.Settings] = None) -> list:
    """One worker per server for server models (parallel), else a single one."""
    return server_pool(m, s) if m.provider == "server" else [None]


async def run_pool(pool: list, items: list, fn: Callable[[Any, Any], Awaitable[None]]) -> None:
    """fn(item, worker) for every item; each worker takes the next item when it is free."""
    todo = list(items)

    async def work(w):
        while todo:
            await fn(todo.pop(0), w)

    tasks = [asyncio.ensure_future(work(w)) for w in pool]
    try:
        await asyncio.gather(*tasks)
    except BaseException:  # one failed or the job was cancelled: stop the others too
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


def pick_duration(m: CloudVideoModel, want_s: float) -> int:
    """Shortest length the API accepts that covers the shot (assembly trims the rest)."""
    ok = sorted(m.durations)
    return next((d for d in ok if d >= want_s), ok[-1])


def estimate_usd(m: CloudVideoModel, want_s: float) -> float:
    return round(m.usd_per_s * pick_duration(m, want_s), 3)


def require_key(m: CloudVideoModel, s: Optional[settings_store.Settings] = None) -> str:
    s = s or settings_store.load()
    if m.provider == "server":  # servers carry their own (optional) key
        if not server_pool(m, s):
            raise ValueError(f"{m.label}: its inference server is no longer in Settings")
        return ""
    key = s.cloud_key(m.provider)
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


async def image_ref(c: httpx.AsyncClient, provider: str, key: str, path: Path) -> Union[str, Path]:
    """A URL for a local image: fal storage for fal (data URIs are meant for tiny files), else a data URI.
    Servers get the file itself (multipart upload)."""
    if provider == "server":
        return path
    data = jpeg_bytes(path)
    if provider == "fal":
        try:
            return await fal_upload(c, key, data, path.stem + ".jpg")
        except (CloudError, httpx.HTTPError, KeyError, ValueError) as exc:
            log.warning("fal upload of %s failed, sending inline: %s", path.name, exc)
    return "data:image/jpeg;base64," + base64.b64encode(data).decode()


def build_input(m: CloudVideoModel, image_uri: Union[str, Path], prompt: str, negative: str, duration: int,
                seed: Optional[int]) -> dict:
    if m.prompt_prefix:
        prompt = f"{m.prompt_prefix} {prompt}"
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


async def _poll(c: httpx.AsyncClient, t0: float, on_tick: Tick, status: str, timeout: float = 0) -> None:
    timeout = timeout or TIMEOUT_S
    if time.monotonic() - t0 > timeout:
        raise CloudError(f"timed out after {timeout:.0f}s (last status {status})")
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


def server_form(m: CloudVideoModel, data: dict) -> tuple[dict, list]:
    """Request dict -> multipart (form fields, files): image paths become JPEG uploads, dicts become JSON."""
    form, files = {"model": m.endpoint}, []
    for k, v in data.items():
        vals = v if isinstance(v, list) else [v]
        if vals and all(isinstance(x, Path) for x in vals):
            files += [(k, (p.stem + ".jpg", jpeg_bytes(p), "image/jpeg")) for p in vals]
        elif v is not None:
            form[k] = json.dumps(v) if isinstance(v, (dict, list)) else str(v).lower() if isinstance(v, bool) else str(v)
    return form, files


async def _run_server(c: httpx.AsyncClient, m: CloudVideoModel, data: dict,
                      srv: settings_store.InferenceServer, on_tick: Tick) -> tuple[str, dict]:
    """vLLM-Omni async video job: POST /videos, poll /videos/{id}, return (content URL, headers)."""
    h = {"Authorization": f"Bearer {srv.api_key}"} if srv.api_key else {}
    base, who = srv.base_url.rstrip("/"), f"{m.label} on {srv.label}"
    form, files = server_form(m, data)
    try:
        r = await c.post(f"{base}/videos", data=form, files=files or None, headers=h)
    except httpx.HTTPError as exc:
        raise CloudError(f"{srv.label} unreachable ({base}): {type(exc).__name__} {exc}") from exc
    if r.status_code >= 400:
        raise CloudError(f"{who} rejected the request: {_error(r)}")
    job, t0 = r.json(), time.monotonic()
    vid = job["id"]
    try:
        while job.get("status") not in ("completed", "failed"):
            await _poll(c, t0, on_tick, job.get("status", "?"), SERVER_TIMEOUT_S)
            try:
                st = await c.get(f"{base}/videos/{vid}", headers=h)
            except httpx.HTTPError as exc:  # network blip: the server keeps rendering, ask again
                log.warning("%s: status check failed (%s), retrying", who, exc)
                continue
            if st.status_code == 404:
                raise CloudError(f"{who}: job {vid} disappeared from the server")
            if st.status_code < 400:
                job = st.json()
    except asyncio.CancelledError:  # job cancelled in the UI: free the server too
        try:
            await c.delete(f"{base}/videos/{vid}", headers=h)
        except httpx.HTTPError:
            pass
        raise
    if job["status"] == "failed":
        err = job.get("error") or {}
        raise CloudError(f"{who} failed: {err.get('message') if isinstance(err, dict) else err}"[:600])
    return f"{base}/videos/{vid}/content", h


async def submit(c: httpx.AsyncClient, m: CloudVideoModel, data: dict, key: str, dest: Path,
                 on_tick: Tick = None, server: Optional[settings_store.InferenceServer] = None) -> None:
    """Run a request on the model's provider and save the resulting MP4 at `dest`.
    Server models run on `server` (default: the first of the model's servers)."""
    h: dict = {}  # fal/Replicate result URLs are public: never send a key there
    if m.provider == "server":
        srv = server or next(iter(server_pool(m)), None)
        if not srv:
            raise CloudError(f"{m.label}: its inference server is no longer in Settings")
        url, h = await _run_server(c, m, data, srv, on_tick)
    else:
        run = _run_fal if m.provider == "fal" else _run_replicate
        url = await run(c, m, data, key, on_tick)
    dest.parent.mkdir(parents=True, exist_ok=True)
    async with c.stream("GET", url, headers=h, timeout=300) as r:
        r.raise_for_status()
        with dest.open("wb") as f:
            async for chunk in r.aiter_bytes():
                f.write(chunk)


async def render(m: CloudVideoModel, image: Path, prompt: str, negative: str, want_s: float, dest: Path,
                 *, seed: Optional[int] = None, on_tick: Tick = None,
                 server: Optional[settings_store.InferenceServer] = None) -> dict:
    """Animate `image` with a remote model and save the MP4 at `dest`. Returns timing/cost info."""
    key = require_key(m)
    duration = pick_duration(m, want_s)
    t0 = time.monotonic()
    async with httpx.AsyncClient(timeout=120) as c:
        data = build_input(m, await image_ref(c, m.provider, key, image), prompt, negative, duration, seed)
        await submit(c, m, data, key, dest, on_tick, server)
    info = {"seed": seed, "duration": duration, "usd": estimate_usd(m, want_s), "provider": m.provider,
            "seconds": round(time.monotonic() - t0, 1)}
    if server:
        info["server"] = server.id
    return info
