"""Every model and engine the app can install on this PC, grouped the way Settings shows them.

Data only (no app imports): scripts/download_models.py reads it too. Item kinds:
- ("hf", repo, file in repo, ComfyUI models subfolder, target name): one file into ComfyUI/models
- ("node", folder, git URL): a ComfyUI custom node (git clone + pip install -r requirements.txt)
- ("ollama", tag): an Ollama model (local mode only)
- ("engine",): the audio engine venv (Kokoro + Qwen3-TTS, its own Python 3.10)
- ("hfdir", repo, folder under engines/audio/models): a whole model repo for the audio engine
"""
from __future__ import annotations

from dataclasses import dataclass, field

AUDIO_PACKAGES = ["kokoro==0.9.4", "qwen-tts==0.1.1", "fastapi", "uvicorn", "soundfile", "numpy<2.3"]
AUDIO_TORCH = ["torch", "torchaudio"]
TORCH_INDEX = "https://download.pytorch.org/whl/cu128"
AUDIO_PYTHON = "3.10"   # Kokoro has no wheels for 3.13


@dataclass(frozen=True)
class Group:
    key: str
    label: str
    gb: float                       # rough download size
    items: tuple
    kind: str = "model"             # model | video | engine (Settings sections)
    hint: str = ""
    needs: tuple = field(default=())  # groups installed first


GROUPS: dict[str, Group] = {g.key: g for g in [
    Group("nodes", "ComfyUI nodes", 0.1, (
        ("node", "ComfyUI-GGUF", "https://github.com/city96/ComfyUI-GGUF"),
        ("node", "ComfyUI-VideoHelperSuite", "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite"),
        ("node", "ComfyUI_IPAdapter_plus", "https://github.com/cubiq/ComfyUI_IPAdapter_plus"),
    ), kind="engine", hint="GGUF loader, video helpers, IPAdapter"),
    Group("sdxl", "SDXL + IPAdapter (images)", 14.5, (
        ("hf", "SG161222/RealVisXL_V5.0", "RealVisXL_V5.0_fp16.safetensors", "checkpoints", "RealVisXL_V5.0_fp16.safetensors"),
        ("hf", "cagliostrolab/animagine-xl-4.0", "animagine-xl-4.0-opt.safetensors", "checkpoints", "animagine-xl-4.0-opt.safetensors"),
        ("hf", "h94/IP-Adapter", "models/image_encoder/model.safetensors", "clip_vision", "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"),
        ("hf", "h94/IP-Adapter", "sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors", "ipadapter", "ip-adapter-plus_sdxl_vit-h.safetensors"),
        ("hf", "h94/IP-Adapter", "sdxl_models/ip-adapter-plus-face_sdxl_vit-h.safetensors", "ipadapter", "ip-adapter-plus-face_sdxl_vit-h.safetensors"),
    ), hint="fast; faces and outfits through IPAdapter"),
    Group("qwenedit", "Qwen-Image-Edit-2511 (images from references)", 15.5, (
        ("hf", "unsloth/Qwen-Image-Edit-2511-GGUF", "qwen-image-edit-2511-Q3_K_S.gguf", "unet", "qwen-image-edit-2511-Q3_K_S.gguf"),
        ("hf", "unsloth/Qwen2.5-VL-7B-Instruct-GGUF", "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf", "text_encoders", "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf"),
        # ComfyUI-GGUF finds the mmproj by name: it must start with the text encoder's name
        ("hf", "unsloth/Qwen2.5-VL-7B-Instruct-GGUF", "mmproj-F16.gguf", "text_encoders", "Qwen2.5-VL-7B-Instruct-mmproj-F16.gguf"),
        ("hf", "Comfy-Org/Qwen-Image_ComfyUI", "split_files/vae/qwen_image_vae.safetensors", "vae", "qwen_image_vae.safetensors"),
        ("hf", "lightx2v/Qwen-Image-Edit-2511-Lightning", "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors", "loras", "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors"),
    ), needs=("nodes",), hint="sheets and the location plate as Picture 1–3; slower, closer likeness"),
    Group("wan5b", "Wan 2.2 5B (default video)", 16.0, (
        ("hf", "Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors", "diffusion_models", "wan2.2_ti2v_5B_fp16.safetensors"),
        ("hf", "Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/vae/wan2.2_vae.safetensors", "vae", "wan2.2_vae.safetensors"),
        ("hf", "Comfy-Org/Wan_2.1_ComfyUI_repackaged", "split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", "text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
    ), kind="video"),
    Group("wan14b", "Wan 2.2 14B (best motion)", 20.0, (
        ("hf", "QuantStack/Wan2.2-I2V-A14B-GGUF", "HighNoise/Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf", "unet", "Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf"),
        ("hf", "QuantStack/Wan2.2-I2V-A14B-GGUF", "LowNoise/Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf", "unet", "Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf"),
        ("hf", "Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/vae/wan_2.1_vae.safetensors", "vae", "wan_2.1_vae.safetensors"),
        ("hf", "Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", "loras", "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"),
        ("hf", "Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", "loras", "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"),
    ), kind="video", needs=("nodes", "wan5b")),
    Group("ltx23", "LTX-2.3 HQ (video + sound)", 30.0, (
        ("hf", "unsloth/LTX-2.3-GGUF", "distilled-1.1/ltx-2.3-22b-distilled-1.1-Q4_K_M.gguf", "unet", "ltx-2.3-22b-distilled-1.1-Q4_K_M.gguf"),
        ("hf", "unsloth/LTX-2.3-GGUF", "text_encoders/ltx-2.3-22b-distilled_embeddings_connectors.safetensors", "text_encoders", "ltx-2.3-22b-distilled_embeddings_connectors.safetensors"),
        ("hf", "unsloth/LTX-2.3-GGUF", "vae/ltx-2.3-22b-distilled_video_vae.safetensors", "vae", "ltx-2.3-22b-distilled_video_vae.safetensors"),
        ("hf", "unsloth/LTX-2.3-GGUF", "vae/ltx-2.3-22b-distilled_audio_vae.safetensors", "vae", "ltx-2.3-22b-distilled_audio_vae.safetensors"),
        ("hf", "unsloth/gemma-3-12b-it-qat-GGUF", "gemma-3-12b-it-qat-UD-Q4_K_XL.gguf", "text_encoders", "gemma-3-12b-it-qat-UD-Q4_K_XL.gguf"),
        ("hf", "Lightricks/LTX-2.3", "ltx-2.3-spatial-upscaler-x2-1.1.safetensors", "latent_upscale_models", "ltx-2.3-spatial-upscaler-x2-1.1.safetensors"),
    ), kind="video", needs=("nodes",)),
    Group("vace", "Wan 2.1 VACE 14B (sheets as video refs)", 11.0, (
        ("hf", "QuantStack/Wan2.1_14B_VACE-GGUF", "Wan2.1_14B_VACE-Q4_K_S.gguf", "unet", "Wan2.1_14B_VACE-Q4_K_S.gguf"),
        ("hf", "Kijai/WanVideo_comfy", "Wan21_T2V_14B_lightx2v_cfg_step_distill_lora_rank32.safetensors", "loras", "Wan21_T2V_14B_lightx2v_cfg_step_distill_lora_rank32.safetensors"),
        ("hf", "Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/vae/wan_2.1_vae.safetensors", "vae", "wan_2.1_vae.safetensors"),
    ), kind="video", needs=("nodes", "wan5b")),
    Group("ollama", "Ollama models (scripts + keyframe check)", 15.0, (
        ("ollama", "qwen2.5:14b-instruct-q4_K_M"),
        ("ollama", "qwen2.5vl:7b"),
    ), kind="engine", hint="local mode only; Claude mode uses Claude Code"),
    Group("voices", "Voices: Kokoro + Qwen3-TTS (design + clone)", 12.0, (
        ("engine",),
        ("hfdir", "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", "Qwen3-TTS-12Hz-1.7B-VoiceDesign"),
        ("hfdir", "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "Qwen3-TTS-12Hz-1.7B-Base"),
    ), kind="engine", hint="a designed voice per character, cloned for every line; Kokoro as the fast fallback"),
    Group("music", "ACE-Step 1.5 (background music)", 10.0, (
        ("hf", "Comfy-Org/ace_step_1.5_ComfyUI_files", "checkpoints/ace_step_1.5_turbo_aio.safetensors", "checkpoints", "ace_step_1.5_turbo_aio.safetensors"),
    ), hint="an instrumental score per episode"),
    Group("foley", "HunyuanVideo-Foley (sound effects from clips)", 6.6, (
        ("node", "ComfyUI-HunyuanVideo-Foley", "https://github.com/phazei/ComfyUI-HunyuanVideo-Foley"),
        ("hf", "phazei/HunyuanVideo-Foley", "hunyuanvideo_foley_fp8_e4m3fn.safetensors", "foley", "hunyuanvideo_foley_fp8_e4m3fn.safetensors"),
        ("hf", "phazei/HunyuanVideo-Foley", "synchformer_state_dict_fp16.safetensors", "foley", "synchformer_state_dict_fp16.safetensors"),
        ("hf", "phazei/HunyuanVideo-Foley", "vae_128d_48k_fp16.safetensors", "foley", "vae_128d_48k_fp16.safetensors"),
    ), needs=("nodes",), hint="footsteps, doors, rain… under the dialogue"),
]}

# Video sets the user can switch on (Settings → Models on this PC); wan5b is always installed
VIDEO_SETS = ("wan14b", "ltx23", "vace")
