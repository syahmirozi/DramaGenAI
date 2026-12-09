"""ComfyUI workflows (API format) built in code so prompts, refs and sizes can vary per shot."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from . import config


class Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, dict] = {}

    def add(self, cls: str, **inputs) -> str:
        nid = str(len(self.nodes) + 1)
        self.nodes[nid] = {"class_type": cls, "inputs": inputs}
        return nid


def out(nid: str, idx: int = 0) -> list:
    return [nid, idx]


@dataclass(frozen=True)
class StylePreset:
    checkpoint: str
    prefix: str
    suffix: str
    negative: str
    sampler: str
    scheduler: str
    steps: int = 28
    cfg: float = 5.0


# Tall SDXL frames drift into manga/storyboard layouts (stacked panels); these tags push back.
PANEL_NEGATIVE = "comic, multiple views, split screen, multiple panels, collage, 4koma, panel border, letterboxed"

STYLES = {
    "realistic": StylePreset(
        checkpoint="RealVisXL_V5.0_fp16.safetensors",
        prefix="cinematic film still, photorealistic, ",
        suffix=", dramatic cinematic lighting, shallow depth of field, 35mm film grain, highly detailed skin",
        negative="cartoon, anime, illustration, 3d render, painting, deformed, disfigured, blurry, lowres, "
                 "bad hands, extra fingers, extra limbs, watermark, text, logo, " + PANEL_NEGATIVE,
        sampler="dpmpp_2m_sde", scheduler="karras"),
    "anime": StylePreset(
        checkpoint="animagine-xl-4.0-opt.safetensors",
        prefix="anime screenshot, ",
        suffix=", detailed background, cinematic lighting, masterpiece, high score, great score, absurdres",
        negative="lowres, bad anatomy, bad hands, extra digits, cropped, worst quality, low quality, low score, "
                 "bad score, average score, signature, watermark, username, blurry, text, photo, 3d, "
                 "speech bubble, " + PANEL_NEGATIVE,
        sampler="euler_ancestral", scheduler="normal"),
}

KEYFRAME_W, KEYFRAME_H = 768, 1344      # SDXL 9:16-ish bucket
PORTRAIT_W, PORTRAIT_H = 832, 1216


def _sdxl_base(g: Graph, style: StylePreset, prompt: str, negative: str):
    ckpt = g.add("CheckpointLoaderSimple", ckpt_name=style.checkpoint)
    pos = g.add("CLIPTextEncode", clip=out(ckpt, 1), text=style.prefix + prompt + style.suffix)
    neg = g.add("CLIPTextEncode", clip=out(ckpt, 1), text=style.negative + (", " + negative if negative else ""))
    return ckpt, pos, neg


def _sample_and_save(g: Graph, style: StylePreset, model, pos, neg, vae, w, h, seed, prefix) -> None:
    latent = g.add("EmptyLatentImage", width=w, height=h, batch_size=1)
    ks = g.add("KSampler", model=model, positive=out(pos), negative=out(neg), latent_image=out(latent),
               seed=seed, steps=style.steps, cfg=style.cfg, sampler_name=style.sampler,
               scheduler=style.scheduler, denoise=1.0)
    img = g.add("VAEDecode", samples=out(ks), vae=vae)
    g.add("SaveImage", images=out(img), filename_prefix=prefix)


def portrait(style_name: str, prompt: str, seed: int, prefix: str) -> dict:
    """Character reference: single person, front-facing, plain background (feeds IPAdapter)."""
    style = STYLES[style_name]
    g = Graph()
    ckpt, pos, neg = _sdxl_base(g, style, prompt, "multiple people, crowd, busy background, hands on face")
    _sample_and_save(g, style, out(ckpt, 0), pos, neg, out(ckpt, 2), PORTRAIT_W, PORTRAIT_H, seed, prefix)
    return g.nodes


IPA_FACE = "ip-adapter-plus-face_sdxl_vit-h.safetensors"
IPA_PLUS = "ip-adapter-plus_sdxl_vit-h.safetensors"       # whole reference: hair, outfit, colours


def _face_refs(g: Graph, model: list, refs: list[str], w: int, h: int, weight: float, end_at: float = 0.85,
               start_at: float = 0.0, ipa_file: str = IPA_FACE) -> list:
    """IPAdapter per ref. One ref: whole frame. Several: vertical strip attention masks
    (left -> right) so faces don't blend.

    start_at > 0 lets the text set the composition first; a face ref applied from step 0 on a tall
    canvas tends to repeat the face top to bottom (stacked panels)."""
    if not refs:
        return model
    ipa = g.add("IPAdapterModelLoader", ipadapter_file=ipa_file)
    clipv = g.add("CLIPVisionLoader", clip_name="CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors")
    n = len(refs)
    for i, ref in enumerate(refs):
        if not ref:  # no reference for this person: keep their strip free
            continue
        img = g.add("LoadImage", image=ref)
        extra = {"attn_mask": _strip_mask(g, i, n, w, h)} if n > 1 else {}
        model = out(g.add("IPAdapterAdvanced", model=model, ipadapter=out(ipa), image=out(img),
                          clip_vision=out(clipv), weight=weight if n == 1 else weight * 0.9,
                          weight_type="linear", combine_embeds="concat", start_at=start_at, end_at=end_at,
                          embeds_scaling="V only", **extra))
    return model


def _strip_mask(g: Graph, i: int, n: int, w: int, h: int) -> list:
    """Vertical strip i of n (left -> right) as a MASK."""
    strip = w // n
    blank = g.add("SolidMask", value=0.0, width=w, height=h)
    band = g.add("SolidMask", value=1.0, width=strip, height=h)
    return out(g.add("MaskComposite", destination=out(blank), source=out(band), x=i * strip, y=0, operation="add"))


def _regions(g: Graph, clip: list, pos: str, regions: list[str], w: int, h: int, strength: float = 1.0) -> str:
    """Per-person prompts (left -> right) applied only inside that person's strip, combined with the
    global prompt, so hair/outfit colours stay with the right person instead of bleeding across."""
    n = len(regions)
    for i, text in enumerate(regions):
        if not text:
            continue
        enc = g.add("CLIPTextEncode", clip=clip, text=text)
        if n > 1:
            enc = g.add("ConditioningSetMask", conditioning=out(enc), mask=_strip_mask(g, i, n, w, h),
                        strength=strength, set_cond_area="default")
        pos = g.add("ConditioningCombine", conditioning_1=out(pos), conditioning_2=out(enc))
    return pos


def keyframe(style_name: str, prompt: str, seed: int, prefix: str, refs: list[str],
             ref_weight: float = 0.6, ref_start: float = 0.0, ipa_file: str = IPA_FACE,
             regions: Optional[list[str]] = None, body_refs: Optional[list[str]] = None,
             body_weight: float = 0.35) -> dict:
    """Shot keyframe. `refs` are uploaded face references, ordered left -> right in frame.

    One ref: face IPAdapter over the whole frame. Several: each ref gets a vertical strip
    attention mask so faces don't blend (the prompt says who stands where).
    regions: per-person tag prompts, same order (see _regions).
    body_refs: full-body sheet views, same order; IPAdapter Plus at a lower weight carries outfit and hair.
    """
    style = STYLES[style_name]
    g = Graph()
    ckpt, pos, neg = _sdxl_base(g, style, prompt, "")
    if regions:
        pos = _regions(g, out(ckpt, 1), pos, regions, KEYFRAME_W, KEYFRAME_H)
    model = _face_refs(g, out(ckpt, 0), refs, KEYFRAME_W, KEYFRAME_H, ref_weight, start_at=ref_start,
                       ipa_file=ipa_file)
    if body_refs and any(body_refs):
        model = _face_refs(g, model, body_refs, KEYFRAME_W, KEYFRAME_H, body_weight, start_at=ref_start,
                           end_at=0.8, ipa_file=IPA_PLUS)
    _sample_and_save(g, style, model, pos, neg, out(ckpt, 2), KEYFRAME_W, KEYFRAME_H, seed, prefix)
    return g.nodes


# Character sheet views: the face close-up is the identity anchor; the body views are rendered from it.
SHEET_VIEWS = {
    "face": (1024, 1024),
    "front": (832, 1216),
    "back": (832, 1216),
}


def sheet_view(style_name: str, prompt: str, seed: int, prefix: str, view: str,
               face_ref: Optional[str] = None, body_ref: Optional[str] = None) -> dict:
    """One view of a character sheet on a plain background.
    front: face IPAdapter from the close-up keeps the same person. back: IPAdapter Plus from the
    front view keeps the outfit (no face ref: the face isn't visible)."""
    style = STYLES[style_name]
    w, h = SHEET_VIEWS[view]
    g = Graph()
    ckpt, pos, neg = _sdxl_base(g, style, prompt, "multiple people, crowd, busy background, " + PANEL_NEGATIVE
                                + (", face, looking at viewer" if view == "back" else ""))
    model = out(ckpt, 0)
    if face_ref and view == "front":
        model = _face_refs(g, model, [face_ref], w, h, 0.7, start_at=0.1, end_at=0.9)
    if body_ref and view == "back":
        model = _face_refs(g, model, [body_ref], w, h, 0.5, start_at=0.2, end_at=0.8, ipa_file=IPA_PLUS)
    _sample_and_save(g, style, model, pos, neg, out(ckpt, 2), w, h, seed, prefix)
    return g.nodes


COVER_W, COVER_H = 768, 1344            # vertical poster, same SDXL bucket as keyframes
COVER_NEGATIVE = ("text, letters, words, title, typography, caption, logo, watermark, signature, "
                  "border, frame, poster text, credits, split screen, collage, multiple panels")


def cover(style_name: str, prompt: str, seed: int, prefix: str, refs: list[str],
          ref_weight: float = 0.5) -> dict:
    """Series cover key art (no lettering; the UI overlays the title). `refs`: up to 2 lead portraits,
    left -> right, wired like keyframes but lighter so the composition stays poster-like."""
    style = STYLES[style_name]
    g = Graph()
    ckpt, pos, neg = _sdxl_base(g, style, prompt, COVER_NEGATIVE)
    model = _face_refs(g, out(ckpt, 0), refs[:2], COVER_W, COVER_H, ref_weight, end_at=0.8)
    _sample_and_save(g, style, model, pos, neg, out(ckpt, 2), COVER_W, COVER_H, seed, prefix)
    return g.nodes


# Qwen-Image-Edit-2511 (GGUF): images from up to 3 reference pictures ("Picture 1..3" in the prompt), the
# local twin of server mode's /images/edits. The text encoder finds its mmproj by name (ComfyUI-GGUF).
QWEN_EDIT_UNET = "qwen-image-edit-2511-Q3_K_S.gguf"     # 9.3 GB: fits a 12 GB card without offload
QWEN_EDIT_UNET_HQ = "qwen-image-edit-2511-Q4_0.gguf"     # 11.9 GB: only with >= 24 GB RAM (else it pages)
QWEN_EDIT_CLIP = "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf"
QWEN_EDIT_VAE = "qwen_image_vae.safetensors"
QWEN_EDIT_LORA = "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors"
QWEN_EDIT_MAX_REFS = 3
QWEN_REF_MP = 0.3   # reference latent size per picture


def total_ram_gb() -> float:
    """Physical RAM (16 when it can't be told)."""
    try:
        import ctypes

        class MemStatus(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        st = MemStatus()
        st.dwLength = ctypes.sizeof(MemStatus)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        return st.ullTotalPhys / 1e9
    except Exception:
        return 16.0


def qwen_edit_unet() -> str:
    """Q4_0 when the PC has the RAM for it (and the file), else Q3_K_S. With 16 GB, Q4_0 + its text encoder
    paged so hard that one 4-step image didn't finish its first step in 10 minutes."""
    ram_gb = total_ram_gb()
    from . import provision, settings_store  # late: the ComfyUI folder is a setting (Settings → This PC)
    hq = provision.comfy_models(settings_store.load()) / "unet" / QWEN_EDIT_UNET_HQ
    return QWEN_EDIT_UNET_HQ if ram_gb >= 24 and hq.is_file() else QWEN_EDIT_UNET


def qwen_edit(prompt: str, negative: str, seed: int, prefix: str, images: list[str], width: int, height: int,
              steps: int = 4) -> dict:
    """Qwen-Image-Edit-2511 + 4-step Lightning LoRA (cfg 1). `images`: uploaded references, Picture 1.. in order;
    none = plain text-to-image."""
    g = Graph()
    unet = g.add("UnetLoaderGGUF", unet_name=qwen_edit_unet())
    model = g.add("LoraLoaderModelOnly", model=out(unet), lora_name=QWEN_EDIT_LORA, strength_model=1.0)
    model = g.add("ModelSamplingAuraFlow", model=out(model), shift=3.1)
    model = g.add("CFGNorm", model=out(model), strength=1.0)
    clip = g.add("CLIPLoaderGGUF", clip_name=QWEN_EDIT_CLIP, type="qwen_image")
    vae = g.add("VAELoader", vae_name=QWEN_EDIT_VAE)
    loads = [g.add("LoadImage", image=name) for name in images[:QWEN_EDIT_MAX_REFS]]
    pics = {f"image{i}": out(n) for i, n in enumerate(loads, 1)}
    # The text encoder sees every picture (identity, "Picture n"). The reference latents go in small:
    # the edit node would scale each to ~1 MP, which on a 12 GB card (3 refs + the frame) takes many
    # minutes per step; ~0.3 MP each keeps faces and outfits.
    pos = g.add("TextEncodeQwenImageEditPlus", clip=out(clip), prompt=prompt, **pics)
    for n in loads:
        small = g.add("ImageScaleToTotalPixels", image=out(n), upscale_method="lanczos", megapixels=QWEN_REF_MP,
                      resolution_steps=16)
        pos = g.add("ReferenceLatent", conditioning=out(pos), latent=out(g.add("VAEEncode", pixels=out(small),
                                                                               vae=out(vae))))
    neg = g.add("TextEncodeQwenImageEditPlus", clip=out(clip), prompt=negative)  # ignored at cfg 1
    conds = [g.add("FluxKontextMultiReferenceLatentMethod", conditioning=out(c),
                   reference_latents_method="index_timestep_zero") for c in (pos, neg)]
    latent = g.add("EmptySD3LatentImage", width=width, height=height, batch_size=1)
    ks = g.add("KSampler", model=out(model), positive=out(conds[0]), negative=out(conds[1]), latent_image=out(latent),
               seed=seed, steps=steps, cfg=1.0, sampler_name="euler", scheduler="simple", denoise=1.0)
    img = g.add("VAEDecode", samples=out(ks), vae=out(vae))
    g.add("SaveImage", images=out(img), filename_prefix=prefix)
    return g.nodes


# Wan 2.1 VACE 14B (GGUF): the keyframe is pinned as frame 0 (control video = keyframe + grey frames, mask 0
# then 1) and the people's sheet fronts, side by side, are the reference image that keeps faces and outfits.
WAN_VACE_UNET = "Wan2.1_14B_VACE-Q4_K_S.gguf"
WAN_VACE_LORA = "Wan21_T2V_14B_lightx2v_cfg_step_distill_lora_rank32.safetensors"


def wan_vace(image: str, prompt: str, negative: str, seed: int, frames: int, prefix: str,
             refs: Optional[list[str]] = None, width: int = 480, height: int = 864, steps: int = 6) -> dict:
    g = Graph()
    unet = g.add("UnetLoaderGGUF", unet_name=WAN_VACE_UNET)
    model = g.add("LoraLoaderModelOnly", model=out(unet), lora_name=WAN_VACE_LORA, strength_model=1.0)
    model = g.add("ModelSamplingSD3", model=out(model), shift=5.0)
    clip = g.add("CLIPLoader", clip_name="umt5_xxl_fp8_e4m3fn_scaled.safetensors", type="wan", device="default")
    vae = g.add("VAELoader", vae_name="wan_2.1_vae.safetensors")
    pos = g.add("CLIPTextEncode", clip=out(clip), text=prompt)
    neg = g.add("CLIPTextEncode", clip=out(clip), text=negative)
    first = g.add("ImageScale", image=out(g.add("LoadImage", image=image)), upscale_method="lanczos",
                  width=width, height=height, crop="center")
    rest = g.add("EmptyImage", width=width, height=height, batch_size=frames - 1, color=0x7F7F7F)
    control = g.add("ImageBatch", image1=out(first), image2=out(rest))
    black = g.add("EmptyImage", width=width, height=height, batch_size=1, color=0)
    white = g.add("EmptyImage", width=width, height=height, batch_size=frames - 1, color=0xFFFFFF)
    mask = g.add("ImageToMask", image=out(g.add("ImageBatch", image1=out(black), image2=out(white))), channel="red")
    extra = {}
    if refs:
        ref = g.add("LoadImage", image=refs[0])
        for name in refs[1:3]:
            ref = g.add("ImageStitch", image1=out(ref), image2=out(g.add("LoadImage", image=name)),
                        direction="right", match_image_size=True, spacing_width=0, spacing_color="white")
        extra["reference_image"] = out(g.add("ResizeAndPadImage", image=out(ref), target_width=width,
                                             target_height=height, padding_color="white", interpolation="lanczos"))
    vace = g.add("WanVaceToVideo", positive=out(pos), negative=out(neg), vae=out(vae), width=width, height=height,
                 length=frames, batch_size=1, strength=1.0, control_video=out(control), control_masks=out(mask),
                 **extra)
    ks = g.add("KSampler", model=out(model), positive=out(vace, 0), negative=out(vace, 1), latent_image=out(vace, 2),
               seed=seed, steps=steps, cfg=1.0, sampler_name="euler", scheduler="simple", denoise=1.0)
    trim = g.add("TrimVideoLatent", samples=out(ks), trim_amount=out(vace, 3))
    dec = g.add("VAEDecode", samples=out(trim), vae=out(vae))
    vid = g.add("CreateVideo", images=out(dec), fps=16.0)
    g.add("SaveVideo", video=out(vid), filename_prefix=prefix, format="mp4", codec="h264")
    return g.nodes


WAN14B_HIGH = "Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf"
WAN14B_LOW = "Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf"
WAN14B_LORA_HIGH = "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"
WAN14B_LORA_LOW = "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"


def wan14b_i2v(image: str, prompt: str, negative: str, seed: int, frames: int, prefix: str,
               width: int = 480, height: int = 864, steps: int = 4) -> dict:
    """Wan 2.2 I2V A14B (GGUF high/low-noise experts) with 4-step Lightning LoRAs, as the official template."""
    g = Graph()
    clip = g.add("CLIPLoader", clip_name="umt5_xxl_fp8_e4m3fn_scaled.safetensors", type="wan", device="default")
    vae = g.add("VAELoader", vae_name="wan_2.1_vae.safetensors")
    pos = g.add("CLIPTextEncode", clip=out(clip), text=prompt)
    neg = g.add("CLIPTextEncode", clip=out(clip), text=negative)
    img = g.add("LoadImage", image=image)
    i2v = g.add("WanImageToVideo", positive=out(pos), negative=out(neg), vae=out(vae), start_image=out(img),
                width=width, height=height, length=frames, batch_size=1)
    models = []
    for unet, lora in ((WAN14B_HIGH, WAN14B_LORA_HIGH), (WAN14B_LOW, WAN14B_LORA_LOW)):
        m = g.add("UnetLoaderGGUF", unet_name=unet)
        m = g.add("LoraLoaderModelOnly", model=out(m), lora_name=lora, strength_model=1.0)
        models.append(g.add("ModelSamplingSD3", model=out(m), shift=5.0))
    half = steps // 2
    high = g.add("KSamplerAdvanced", model=out(models[0]), add_noise="enable", noise_seed=seed, steps=steps, cfg=1.0,
                 sampler_name="euler", scheduler="simple", positive=out(i2v, 0), negative=out(i2v, 1),
                 latent_image=out(i2v, 2), start_at_step=0, end_at_step=half, return_with_leftover_noise="enable")
    low = g.add("KSamplerAdvanced", model=out(models[1]), add_noise="disable", noise_seed=seed, steps=steps, cfg=1.0,
                sampler_name="euler", scheduler="simple", positive=out(i2v, 0), negative=out(i2v, 1),
                latent_image=out(high), start_at_step=half, end_at_step=10000, return_with_leftover_noise="disable")
    dec = g.add("VAEDecode", samples=out(low), vae=out(vae))
    vid = g.add("CreateVideo", images=out(dec), fps=16.0)
    g.add("SaveVideo", video=out(vid), filename_prefix=prefix, format="mp4", codec="h264")
    return g.nodes


LTX_UNET = "ltx-2.3-22b-distilled-1.1-Q4_K_M.gguf"
LTX_UNET_FALLBACK = "ltx-2.3-22b-distilled-1.1-Q3_K_M.gguf"
LTX_GEMMA = "gemma-3-12b-it-qat-UD-Q4_K_XL.gguf"
LTX_CONNECTORS = "ltx-2.3-22b-distilled_embeddings_connectors.safetensors"
LTX_VAE = "ltx-2.3-22b-distilled_video_vae.safetensors"
LTX_AUDIO_VAE = "ltx-2.3-22b-distilled_audio_vae.safetensors"
LTX_UPSCALER = "ltx-2.3-spatial-upscaler-x2-1.1.safetensors"
LTX_SIGMAS = "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"  # distilled, 8 steps
LTX_SIGMAS_STAGE2 = "0.85, 0.7250, 0.4219, 0.0"  # refine after x2 upscale
LTX_NEGATIVE = "pc game, console game, video game, cartoon, childish, ugly"


def ltx_unet() -> str:
    """Q4 unet if present in ComfyUI's unet folder, else the Q3 one (checked per build, so a finished download is picked up)."""
    return LTX_UNET if (config.COMFY_MODELS_DIR / "unet" / LTX_UNET).is_file() else LTX_UNET_FALLBACK


def _ltx_half(v: int) -> int:
    """Stage-1 side: half of v as a multiple of 32 (so the x2 upscale lands on a multiple of 64)."""
    return max(32, round(v / 64) * 32)


def ltx23_i2v(image: str, prompt: str, negative: str, seed: int, frames: int, prefix: str,
              width: int = 480, height: int = 864, fps: int = 24, audio: bool = True,
              upscale: bool = True) -> dict:
    """LTX-2.3 distilled (GGUF) image-to-video with generated audio, as the official template.

    upscale: stage 1 at half size, x2 latent upscale, 3-step stage-2 refine (final size snaps to 2x stage 1).
    Without it: single stage at full size.
    """
    if upscale:
        w1, h1 = _ltx_half(width), _ltx_half(height)
        width, height = w1 * 2, h1 * 2
    else:
        w1, h1 = width, height
    g = Graph()
    model = g.add("UnetLoaderGGUF", unet_name=ltx_unet())
    clip = g.add("DualCLIPLoaderGGUF", clip_name1=LTX_GEMMA, clip_name2=LTX_CONNECTORS, type="ltxv")
    vae = g.add("VAELoader", vae_name=LTX_VAE)
    pos = g.add("CLIPTextEncode", clip=out(clip), text=prompt)
    neg = g.add("CLIPTextEncode", clip=out(clip), text=LTX_NEGATIVE + ", " + negative)
    cond = g.add("LTXVConditioning", positive=out(pos), negative=out(neg), frame_rate=float(fps))
    src = g.add("LoadImage", image=image)

    def prep(w, h):
        img = g.add("ImageScale", image=out(src), upscale_method="lanczos", width=w, height=h, crop="center")
        return g.add("LTXVPreprocess", image=out(img), img_compression=18)

    def sample(latent, noise_seed, sigmas, positive, negative_):
        guider = g.add("CFGGuider", model=out(model), positive=positive, negative=negative_, cfg=1.0)
        return g.add("SamplerCustomAdvanced", noise=out(g.add("RandomNoise", noise_seed=noise_seed)),
                     guider=out(guider), sampler=out(g.add("KSamplerSelect", sampler_name="euler")),
                     sigmas=out(g.add("ManualSigmas", sigmas=sigmas)), latent_image=latent)

    # stage 1
    vlat = g.add("EmptyLTXVLatentVideo", width=w1, height=h1, length=frames, batch_size=1)
    vlat = g.add("LTXVImgToVideoInplace", vae=out(vae), image=out(prep(w1, h1)), latent=out(vlat),
                 strength=0.7 if upscale else 1.0, bypass=False)
    latent = out(vlat)
    if audio:
        avae = g.add("VAELoader", vae_name=LTX_AUDIO_VAE)
        alat = g.add("LTXVEmptyLatentAudio", audio_vae=out(avae), frames_number=frames, frame_rate=fps, batch_size=1)
        latent = out(g.add("LTXVConcatAVLatent", video_latent=out(vlat), audio_latent=out(alat)))
    sampled = sample(latent, seed, LTX_SIGMAS, out(cond, 0), out(cond, 1))

    if upscale:
        # middle: split, x2 upscale video latent, re-inject the full-size image
        if audio:
            sep1 = g.add("LTXVSeparateAVLatent", av_latent=out(sampled))
            v1, a1 = out(sep1, 0), out(sep1, 1)
        else:
            v1, a1 = out(sampled), None
        up = g.add("LTXVLatentUpsampler", samples=v1, vae=out(vae),
                   upscale_model=out(g.add("LatentUpscaleModelLoader", model_name=LTX_UPSCALER)))
        v2 = g.add("LTXVImgToVideoInplace", vae=out(vae), image=out(prep(width, height)), latent=out(up),
                   strength=1.0, bypass=False)
        latent = out(v2)
        if audio:
            latent = out(g.add("LTXVConcatAVLatent", video_latent=out(v2), audio_latent=a1))
        # stage 2: refine with guides cropped to the stage-1 latent
        crop = g.add("LTXVCropGuides", positive=out(cond, 0), negative=out(cond, 1), latent=v1)
        sampled = sample(latent, seed + 1, LTX_SIGMAS_STAGE2, out(crop, 0), out(crop, 1))

    video_latent, audio_out = out(sampled), None
    if audio:
        sep = g.add("LTXVSeparateAVLatent", av_latent=out(sampled))
        video_latent = out(sep, 0)
        audio_out = out(g.add("LTXVAudioVAEDecode", samples=out(sep, 1), audio_vae=out(avae)))
    dec = g.add("VAEDecodeTiled", samples=video_latent, vae=out(vae), tile_size=512, overlap=64,
                temporal_size=4096, temporal_overlap=4)
    extra = {"audio": audio_out} if audio_out else {}
    vid = g.add("CreateVideo", images=out(dec), fps=float(fps), **extra)
    g.add("SaveVideo", video=out(vid), filename_prefix=prefix, format="mp4", codec="h264")
    return g.nodes


def wan_i2v(image: str, prompt: str, negative: str, seed: int, frames: int, prefix: str,
            width: int = config.CLIP_W, height: int = config.CLIP_H, steps: int = config.CLIP_STEPS) -> dict:
    """Wan 2.2 TI2V 5B image-to-video."""
    g = Graph()
    unet = g.add("UNETLoader", unet_name="wan2.2_ti2v_5B_fp16.safetensors", weight_dtype=config.CLIP_DTYPE)
    clip = g.add("CLIPLoader", clip_name="umt5_xxl_fp8_e4m3fn_scaled.safetensors", type="wan", device="default")
    vae = g.add("VAELoader", vae_name="wan2.2_vae.safetensors")
    model = g.add("ModelSamplingSD3", model=out(unet), shift=8.0)
    pos = g.add("CLIPTextEncode", clip=out(clip), text=prompt)
    neg = g.add("CLIPTextEncode", clip=out(clip), text=negative)
    img = g.add("LoadImage", image=image)
    latent = g.add("Wan22ImageToVideoLatent", vae=out(vae), start_image=out(img), width=width, height=height,
                   length=frames, batch_size=1)
    ks = g.add("KSampler", model=out(model), positive=out(pos), negative=out(neg), latent_image=out(latent),
               seed=seed, steps=steps, cfg=5.0, sampler_name="uni_pc", scheduler="simple", denoise=1.0)
    dec = g.add("VAEDecode", samples=out(ks), vae=out(vae))
    vid = g.add("CreateVideo", images=out(dec), fps=float(config.CLIP_FPS))
    g.add("SaveVideo", video=out(vid), filename_prefix=prefix, format="mp4", codec="h264")
    return g.nodes


# ACE-Step 1.5 turbo (all-in-one checkpoint, native ComfyUI): an instrumental score; settings from the
# bundled template (audio_ace_step_1_5_checkpoint: shift 3, 8 steps, cfg 1, euler/simple).
ACE_CKPT = "ace_step_1.5_turbo_aio.safetensors"


def ace_music(tags: str, seconds: float, seed: int, prefix: str, bpm: int = 90, key: str = "A minor",
              lyrics: str = "[Instrumental]") -> dict:
    g = Graph()
    ckpt = g.add("CheckpointLoaderSimple", ckpt_name=ACE_CKPT)
    model = g.add("ModelSamplingAuraFlow", model=out(ckpt, 0), shift=3.0)
    pos = g.add("TextEncodeAceStepAudio1.5", clip=out(ckpt, 1), tags=tags, lyrics=lyrics, seed=seed, bpm=bpm,
                duration=float(seconds), timesignature="4", language="en", keyscale=key, generate_audio_codes=True,
                cfg_scale=2.0, temperature=0.85, top_p=0.9, top_k=0, min_p=0.0)
    neg = g.add("ConditioningZeroOut", conditioning=out(pos))
    latent = g.add("EmptyAceStep1.5LatentAudio", seconds=float(seconds), batch_size=1)
    ks = g.add("KSampler", model=out(model), positive=out(pos), negative=out(neg), latent_image=out(latent),
               seed=seed, steps=8, cfg=1.0, sampler_name="euler", scheduler="simple", denoise=1.0)
    audio = g.add("VAEDecodeAudio", samples=out(ks), vae=out(ckpt, 2))
    g.add("SaveAudio", audio=out(audio), filename_prefix=prefix)
    return g.nodes


# HunyuanVideo-Foley (phazei/ComfyUI-HunyuanVideo-Foley): sound effects that follow the clip's frames.
FOLEY_MODEL = "hunyuanvideo_foley_fp8_e4m3fn.safetensors"
FOLEY_VAE = "vae_128d_48k_fp16.safetensors"
FOLEY_SYNC = "synchformer_state_dict_fp16.safetensors"
FOLEY_NEGATIVE = "speech, talking, voices, dialogue, singing, music, noisy, harsh"


def foley(video: str, prompt: str, seconds: float, seed: int, prefix: str, steps: int = 50) -> dict:
    """`video`: an uploaded clip. Speech and music are kept out (dialogue and score are mixed separately)."""
    g = Graph()
    model = g.add("HunyuanModelLoader", model_name=FOLEY_MODEL, precision="bf16", quantization="auto")
    deps = g.add("HunyuanDependenciesLoader", vae_name=FOLEY_VAE, synchformer_name=FOLEY_SYNC)
    parts = g.add("GetVideoComponents", video=out(g.add("LoadVideo", file=video)))
    sfx = g.add("HunyuanFoleySampler", hunyuan_model=out(model), hunyuan_deps=out(deps), frame_rate=out(parts, 2),
                duration=float(min(60.0, max(1.0, seconds))), prompt=prompt, negative_prompt=FOLEY_NEGATIVE,
                cfg_scale=4.5, steps=steps, sampler="euler", batch_size=1, seed=seed, force_offload=True,
                image=out(parts, 0))
    g.add("SaveAudio", audio=out(sfx, 0), filename_prefix=prefix)
    return g.nodes
