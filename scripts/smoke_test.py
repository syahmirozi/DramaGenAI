"""Phase 0 smoke test: SDXL keyframe -> Wan 2.2 TI2V clip, via the ComfyUI API.

Requires ComfyUI running (scripts/start_comfyui.ps1). Stdlib only.
Usage: python scripts/smoke_test.py [image|video|all]
"""
import json
import sys
import time
import urllib.request
import uuid
from pathlib import Path

COMFY = "http://127.0.0.1:8188"
OUT = Path(__file__).resolve().parent.parent / "projects" / "_smoke"


def api(path, data=None):
    req = urllib.request.Request(
        COMFY + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def run(workflow, label):
    t0 = time.time()
    pid = api("/prompt", {"prompt": workflow, "client_id": str(uuid.uuid4())})["prompt_id"]
    print(f"[{label}] queued {pid}", flush=True)
    while True:
        hist = api(f"/history/{pid}")
        if pid in hist:
            status = hist[pid]["status"]
            if status.get("status_str") == "error":
                raise RuntimeError(json.dumps(status["messages"], indent=1)[-2000:])
            break
        time.sleep(2)
    files = []
    for node_out in hist[pid]["outputs"].values():
        for key in ("images", "gifs", "videos"):
            for f in node_out.get(key, []):
                files.append(f)
    OUT.mkdir(parents=True, exist_ok=True)
    saved = []
    for f in files:
        q = f"filename={f['filename']}&subfolder={f['subfolder']}&type={f['type']}"
        with urllib.request.urlopen(f"{COMFY}/view?{q}") as r:
            p = OUT / f["filename"]
            p.write_bytes(r.read())
            saved.append(p)
    print(f"[{label}] done in {time.time() - t0:.0f}s -> {[str(s) for s in saved]}", flush=True)
    return saved, files


def image_workflow(prompt):
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "RealVisXL_V5.0_fp16.safetensors"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": prompt}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": "blurry, lowres, deformed, watermark, text"}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": 768, "height": 1344, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0],
            "seed": 42, "steps": 25, "cfg": 5.0, "sampler_name": "dpmpp_2m_sde", "scheduler": "karras", "denoise": 1.0}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "smoke/keyframe"}},
    }


def video_workflow(image_name, prompt, length=49):
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_ti2v_5B_fp16.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "wan2.2_vae.safetensors"}},
        "4": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": 8.0}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": "static, blurry, distorted face, extra limbs, subtitles, watermark"}},
        "7": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "8": {"class_type": "Wan22ImageToVideoLatent", "inputs": {
            "vae": ["3", 0], "start_image": ["7", 0], "width": 704, "height": 1280, "length": length, "batch_size": 1}},
        "9": {"class_type": "KSampler", "inputs": {
            "model": ["4", 0], "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["8", 0],
            "seed": 42, "steps": 20, "cfg": 5.0, "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1.0}},
        "10": {"class_type": "VAEDecode", "inputs": {"samples": ["9", 0], "vae": ["3", 0]}},
        "11": {"class_type": "CreateVideo", "inputs": {"images": ["10", 0], "fps": 24.0}},
        "12": {"class_type": "SaveVideo", "inputs": {"video": ["11", 0], "filename_prefix": "smoke/clip", "format": "mp4", "codec": "h264"}},
    }


def upload_image(path):
    boundary = uuid.uuid4().hex
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{path.name}\"\r\n"
        f"Content-Type: image/png\r\n\r\n"
    ).encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"{COMFY}/upload/image", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())["name"]


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    scene = ("cinematic vertical shot, a young woman in a red coat standing on a rainy city street at night, "
             "neon reflections, emotional expression, shallow depth of field, film still")
    img = None
    if mode in ("image", "all"):
        saved, _ = run(image_workflow(scene), "image")
        img = saved[0]
    if mode in ("video", "all"):
        img = img or sorted(OUT.glob("keyframe*.png"))[-1]
        name = upload_image(img)
        run(video_workflow(name, scene + ", she slowly turns her head toward the camera, rain falling"), "video")


if __name__ == "__main__":
    main()
