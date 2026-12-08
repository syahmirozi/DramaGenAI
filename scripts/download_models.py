"""Download the ComfyUI models DramaGenAI needs.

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

# (repo_id, file in repo, target subfolder, target filename)
MODELS = [
    # --- Keyframes: SDXL checkpoints (style selectable per project) ---
    ("SG161222/RealVisXL_V5.0", "RealVisXL_V5.0_fp16.safetensors", "checkpoints", "RealVisXL_V5.0_fp16.safetensors"),
    ("cagliostrolab/animagine-xl-4.0", "animagine-xl-4.0-opt.safetensors", "checkpoints", "animagine-xl-4.0-opt.safetensors"),
    # --- Character consistency: IPAdapter Plus (no insightface needed) ---
    ("h94/IP-Adapter", "models/image_encoder/model.safetensors", "clip_vision", "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"),
    ("h94/IP-Adapter", "sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors", "ipadapter", "ip-adapter-plus_sdxl_vit-h.safetensors"),
    ("h94/IP-Adapter", "sdxl_models/ip-adapter-plus-face_sdxl_vit-h.safetensors", "ipadapter", "ip-adapter-plus-face_sdxl_vit-h.safetensors"),
    # --- Video: Wan 2.2 TI2V 5B (native ComfyUI nodes) ---
    ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors", "diffusion_models", "wan2.2_ti2v_5B_fp16.safetensors"),
    ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/vae/wan2.2_vae.safetensors", "vae", "wan2.2_vae.safetensors"),
    ("Comfy-Org/Wan_2.1_ComfyUI_repackaged", "split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", "text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
]

# Optional sets:  python scripts/download_models.py wan14b ltx23
EXTRA = {
    # Wan 2.2 I2V A14B: two GGUF experts (Q4_K_S fits 12 GB VRAM / 16 GB RAM) + 4-step Lightning LoRAs
    "wan14b": [
        ("QuantStack/Wan2.2-I2V-A14B-GGUF", "HighNoise/Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf", "unet", "Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf"),
        ("QuantStack/Wan2.2-I2V-A14B-GGUF", "LowNoise/Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf", "unet", "Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf"),
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/vae/wan_2.1_vae.safetensors", "vae", "wan_2.1_vae.safetensors"),
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", "loras", "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"),
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", "loras", "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"),
    ],
    # LTX-2.3 distilled (video + audio): Q3_K_M GGUF + Gemma-3 12B GGUF text encoder
    "ltx23": [
        ("unsloth/LTX-2.3-GGUF", "distilled-1.1/ltx-2.3-22b-distilled-1.1-Q3_K_M.gguf", "unet", "ltx-2.3-22b-distilled-1.1-Q3_K_M.gguf"),
        ("unsloth/LTX-2.3-GGUF", "text_encoders/ltx-2.3-22b-distilled_embeddings_connectors.safetensors", "text_encoders", "ltx-2.3-22b-distilled_embeddings_connectors.safetensors"),
        ("unsloth/LTX-2.3-GGUF", "vae/ltx-2.3-22b-distilled_video_vae.safetensors", "vae", "ltx-2.3-22b-distilled_video_vae.safetensors"),
        ("unsloth/LTX-2.3-GGUF", "vae/ltx-2.3-22b-distilled_audio_vae.safetensors", "vae", "ltx-2.3-22b-distilled_audio_vae.safetensors"),
        ("unsloth/gemma-3-12b-it-qat-GGUF", "gemma-3-12b-it-qat-UD-Q4_K_XL.gguf", "text_encoders", "gemma-3-12b-it-qat-UD-Q4_K_XL.gguf"),
        ("Lightricks/LTX-2.3", "ltx-2.3-spatial-upscaler-x2-1.1.safetensors", "latent_upscale_models", "ltx-2.3-spatial-upscaler-x2-1.1.safetensors"),
    ],
    # Qwen-Image-Edit-2511 (images from reference pictures, like server mode): Q4_0 GGUF + Qwen2.5-VL 7B GGUF
    # text encoder (its mmproj must sit next to it, named after it: ComfyUI-GGUF finds it by name) + 4-step LoRA
    "qwenedit": [
        ("unsloth/Qwen-Image-Edit-2511-GGUF", "qwen-image-edit-2511-Q4_0.gguf", "unet", "qwen-image-edit-2511-Q4_0.gguf"),
        ("unsloth/Qwen2.5-VL-7B-Instruct-GGUF", "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf", "text_encoders", "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf"),
        ("unsloth/Qwen2.5-VL-7B-Instruct-GGUF", "mmproj-F16.gguf", "text_encoders", "Qwen2.5-VL-7B-Instruct-mmproj-F16.gguf"),
        ("Comfy-Org/Qwen-Image_ComfyUI", "split_files/vae/qwen_image_vae.safetensors", "vae", "qwen_image_vae.safetensors"),
        ("lightx2v/Qwen-Image-Edit-2511-Lightning", "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors", "loras", "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors"),
    ],
    # Wan 2.1 VACE 14B (video from a keyframe + character references): Q4_K_S GGUF + lightx2v step-distill LoRA;
    # uses the Wan 2.1 VAE and umt5 encoder already downloaded for wan14b / wan5b
    "vace": [
        ("QuantStack/Wan2.1_14B_VACE-GGUF", "Wan2.1_14B_VACE-Q4_K_S.gguf", "unet", "Wan2.1_14B_VACE-Q4_K_S.gguf"),
        ("Kijai/WanVideo_comfy", "Wan21_T2V_14B_lightx2v_cfg_step_distill_lora_rank32.safetensors", "loras", "Wan21_T2V_14B_lightx2v_cfg_step_distill_lora_rank32.safetensors"),
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/vae/wan_2.1_vae.safetensors", "vae", "wan_2.1_vae.safetensors"),
    ],
    # Higher-quality LTX-2.3 weights (less quantization loss; partially offloaded on 12 GB)
    "ltx23hq": [
        ("unsloth/LTX-2.3-GGUF", "distilled-1.1/ltx-2.3-22b-distilled-1.1-Q4_K_M.gguf", "unet", "ltx-2.3-22b-distilled-1.1-Q4_K_M.gguf"),
    ],
}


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
