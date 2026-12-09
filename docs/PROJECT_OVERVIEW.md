# DramaGenAI — Project Overview

*Last updated: 2026-12-08 (desktop app; every model runs on this PC, with Claude Code for text + this PC, or on the inference servers, chosen at startup). Keep this file current; detailed build history and benchmarks are in [PLAN.md](../PLAN.md).*

## Goal

Generate **vertical AI short dramas** (ReelShort/DramaBox style, 15–120 s, 9:16) with a **desktop app**. At startup the user picks where every model runs: **this PC** (Ollama, ComfyUI, Kokoro) or **the inference servers** (vLLM on 2× DGX Spark). The app writes the script, generates consistent characters, keyframes, moving clips and voices, and delivers a finished MP4 with subtitles; phones can open it on the LAN.

```mermaid
flowchart TD
  A[Premise, genre, style, length, video mode] --> B[Script: outline + beats → scenes/shots/dialogue]
  B --> C{User edits in UI}
  C --> D[Character portraits]
  D --> E[Keyframe per shot + AI quality check]
  B --> V[Voice per dialogue line]
  E --> F{Video mode}
  F -->|kenburns| G
  F -->|wan5b / wan14b / ltx23| H[AI video clip per shot] --> G
  V --> G[Assemble 1080×1920 MP4: clips + voices + subtitles + music]
  G --> I[Watch / download on phone]
```

## Status

| # | Phase | Status | Notes |
|---|---|---|---|
| 0 | Setup (ComfyUI, models, ffmpeg, Kokoro) | ✅ Done | Venvs, scripts/download_models.py |
| 1 | Script engine | ✅ Done | Ollama qwen2.5:14b; optional ChatGPT via OpenAI API key (Settings) |
| 2 | Visuals | ✅ Done | SDXL + IPAdapter face, qwen2.5vl QC with up to 2 retries |
| 3 | Motion + voice | ✅ Done | 4 video modes; Kokoro TTS |
| 4 | Assembly | ✅ Done | ffmpeg; ASS subtitles; optional music upload |
| 5 | Web UI | ✅ Done | Phone-first, PWA manifest, live job progress, per-shot regenerate, Settings |
| — | Deployment | ♻️ Replaced | Servy services removed in favour of the desktop app (`scripts/uninstall_services.ps1` once) |
| — | **Desktop app + local/server mode** | ✅ Built, server mode live-tested for video only | Tauri shell (`desktop/`), startup choice, child-process engines, every stage routed by mode (images/voices via vLLM-Omni), workspace folder setting. Needs image + TTS models deployed on a Spark to run server mode end to end |
| — | **Claude + this PC mode** | ✅ Built, live-tested for script + keyframe check | Claude Code CLI writes scripts/series/tags and checks keyframes; ComfyUI (SDXL, Wan 2.2, LTX-2.3) + Kokoro on this PC, no Ollama. Models and effort in Settings |
| — | Qwen-Image-Edit-2511 + Wan 2.1 VACE 14B on this PC | ✅ Built, live-tested | Qwen-Edit (Q3_K_S on 16 GB RAM) ~90 s/keyframe and far better staging than SDXL; make sheets with it too. VACE ~15 min per 4 s clip |
| — | **Startup check + installs** | ✅ Built, installer live-tested (audio engine venv, Qwen3-TTS models) | After the mode is picked: missing nodes/models/engine/Ollama models install with progress; Settings → Models on this PC |
| — | **Voices: Qwen3-TTS voice sheets, Higgs TTS 3 on servers** | ✅ Built, local voices live-tested (Higgs not yet: needs it on a Spark) | Designed voice per character (~30 s) + clone per line (~8 s); Higgs emotion tags; Kokoro fallback |
| — | **Music (ACE-Step 1.5) + Foley (HunyuanVideo-Foley)** | ✅ Built, score live-tested; Foley in the EP1 run | Sound stage; Foley under the dialogue, score unless music was uploaded. Clips with their own sound (LTX-2.3) skip Foley and their audio is mixed instead. Server modes: optional "music" role on ACE-Step's API server (not live-tested) |
| — | **Claude + server mode** | ✅ Built (server media paths not live-tested beyond video) | Claude writes + checks; images/voices/video on vLLM-Omni. "What your servers need" dialog lists missing models with the `vllm serve` command (vLLM can't load models remotely) |
| — | **ComfyUI auto-detect + ComfyUI Desktop** | ✅ Built | Finds a running ComfyUI or an install on disk (git, portable, Desktop, comfy-cli) and saves it; ComfyUI URL setting; folders asked from the running ComfyUI |
| — | **Formats: ad / promotion, documentary, narrated story (horror)** | ✅ Built, scripts live-tested with Claude | Format picked at creation (series or standalone). Ads: product brief + photos (reference in product shots) + logo, voice-over, 3 s end card with CTA. Documentary: narrator + B-roll, facts only from premise/notes. Narrated story: first-person storyteller (c1's designed voice). Horror is also a drama genre with its own score tags |
| — | **Export / import** | ✅ Built | Series (with episodes) or standalone drama as one .zip; Import on the Series page; a taken id is imported as a copy |
| — | **Data folder + multi-URL servers** | ✅ Built | Everything in a folder the user picks; one server entry per machine with a URL per vLLM port |
| — | Video model upgrade | ✅ Done | Wan 2.2 14B + LTX-2.3 HQ added; comparison page |
| — | Series + episodes | ✅ Built (needs API restart) | Series bible, storyline, shared characters, cover; episodes in `projects/<sid>/episodes/epNN/` |
| — | Analytics + Publish pages, shadcn UI | ✅ Built (needs UI build + API restart) | Dock: Series · Analytics · Publish · Settings |
| — | Keyframe collage fix | ✅ Built (needs API restart) | IPAdapter starts at 30%, panel negatives, pixel collage check + re-roll, VLM `panels` cap |
| — | Reference sheets (characters, looks, locations) | ✅ Built (needs deploy) | Face/front/back sheet per look, outfit/age looks per scene, location plates, image-model tags, regional prompts per person, identity QC |
| — | Video editor (Publish page) | ✅ Built (needs deploy) | Clips from the assembled cut: split/trim/reorder/duplicate, speed 0.25–2x, 8 filters, 7 transitions, freeze ending, text overlays, re-timed captions; render becomes the publish source |
| — | Cloud scene mode | ✅ Built, **not live-tested** (user asked to wait) | `fal_kling3_scene`, `fal_seedance2_scene`: one clip per scene, sheets as refs, dialogue spoken with lip-sync |
| — | Cloud video providers | ✅ Built (needs deploy) | fal.ai + Replicate; Seedance 2.0, Kling 3.0/2.5, Veo 3.1 Fast, Hailuo 02, custom models; keys + budget in Settings |
| — | Inference servers (vLLM / DGX Spark) | ✅ Built | Add server + test (models, chat probe, voices); one model per job; video models as modes (MiniMax H3 first-frame per shot, FastH3 Omni reference, scenes), parallel across servers |
| 6 | n8n automation | ⬜ Optional | Batch/scheduled generation, auto-posting |

## Current defaults

| Setting | Value | Where |
|---|---|---|
| Mode | Asked at every start (can be remembered); `local` = Ollama + ComfyUI + Kokoro, `claude` = Claude Code CLI for text + QC with ComfyUI + Kokoro, `server` = vLLM roles, `claude_server` = Claude for text + QC, vLLM for images/voices/video | Startup screen / Settings |
| Claude mode models | `sonnet` for scripts and keyframe check, CLI default effort | Settings → Claude Code |
| Server roles | script, vision, image, tts: one server + model each; voices mapped per gender | Settings → Server models |
| Server image sizes | face 1024², body/keyframe/plate/cover 768×1344 | `config.SERVER_SIZES` |
| Workspace | `projects/` next to the app (Settings → Workspace folder, applies on restart) | `settings.workspace` |
| Image models | RealVisXL 5 (realistic), Animagine XL 4 (anime); or Qwen-Image-Edit-2511 with references (Settings → This PC → Image model) | `workflows.STYLES`, `settings.local.image_model` |
| Video default for new projects | `wan5b` | `schemas.ProjectCreate.video_mode` |
| Cloud video budget | $5 per clips job (estimate checked before the first request) | Settings page / `data/settings.json` |
| Keyframe IPAdapter start | 0.3 (0 caused stacked-panel collages) | `config.KF_REF_START` |
| Voices | Qwen3-TTS: one designed voice per character, cloned per line (`settings.local.voice_engine = qwen3`); Kokoro fallback, 6 per gender; narrator Kokoro `bm_daniel` | `voice_sheets.py`, `config.VOICES` |
| Music / Foley | On on this PC; server modes: music when a music model is picked (ACE-Step API server), no Foley | `settings.local.music`, `settings.local.foley`, server role `music` |
| Data folder | Chosen on the startup screen / Settings (default: next to the app); projects can stay elsewhere via the projects folder | `home.py` |
| Output | 1080×1920 @24, H.264 + AAC | `config.OUT_*` |

## Decisions made

| Topic | Decision | Why |
|---|---|---|
| Orchestration | Backend owns the pipeline; n8n optional later | Long GPU jobs, retries and files are awkward in n8n |
| Language | English dialogue | Best local TTS quality (Kokoro) |
| Style | Selectable per project: realistic / anime | User choice |
| Video models | User picks per project; decides "best" from comparisons | User prefers quality over speed |
| Video quality favourite | LTX-2.3 looks and sounds best to the user; now runs HQ (Q4 + x2 upscale, 576×1024) | Comparison 2026-10-18 |
| ChatGPT | API key, not ChatGPT subscription; scripts only | Subscriptions don't include API access; encoders can't be swapped (see below) |
| Hosting | Desktop app (Tauri) instead of Windows services; optional LAN access, no login | 2026-12-08 |
| Desktop shell | Tauri v2; backend stays Python and runs as the shell's child | User choice 2026-12-08 |
| Server images / voices | vLLM-Omni image model with reference editing; vLLM-Omni TTS | User choice 2026-12-08 |
| One provider per session | Every model follows the startup choice; the OpenAI script writer was removed (a saved key is kept, unused) | 2026-12-08 |
| Series | Every new drama is a series; older standalone dramas can be **copied** into a series as EP 1 ("Turn into series") | 2026-10-19 |
| UI kit | shadcn/ui + Tailwind; old hand-rolled UI files deleted; chart palette validated for dark mode + colour-blind readers | 2026-10-19 |
| Version control | Local git repo (no remote); `projects/`, `data/`, `logs/`, build output ignored | 2026-10-19 |
| Cloud video | fal.ai as the aggregator (OpenArt has no public API), Replicate as a second provider; paid per clip, user opts in per project | 2026-10-22 |
| Inference servers | The user's own OpenAI-compatible servers (2× DGX Spark, vLLM / vLLM-Omni) are a provider for scripts, keyframe checks and video; choose "this PC" or "server" per role; local Ollama must not idle when unused | 2026-12-07 |
| Claude provider | Third mode: Claude Code CLI (user's login) for every text job + the keyframe check; images/video/voices stay on this PC. FastH3/MiniMax-H3 can't run locally (16 GB RAM) | 2026-12-08 |
| Voices | Qwen3-TTS (Apache) as the main local engine; Higgs TTS 3 on the DGX Spark (best emotion, Boson creator licence: own channels OK with credit, not bundled in the installer); Kokoro fallback | 2026-12-08 |
| Sound | ACE-Step 1.5 music + HunyuanVideo-Foley | 2026-12-08 |
| Formats | Ads take product + photos (first photo = reference) and end on a logo/CTA card; documentaries are narrator + B-roll with facts only from the user's notes (no web research); horror is both a drama genre and a narrated first-person story format | 2026-12-09 |
| Startup | Every start checks and installs what the chosen mode needs | 2026-12-08 |
| Build mode | Ask "sub-agents or inline" before long tasks | User preference |

**Why ChatGPT can't replace a video model's text encoder:** models like LTX (Gemma) and MiniMax-H3 (Qwen3-VL) read the encoder's *internal hidden states*, not text. Only the model's own encoder works there. ChatGPT can still write and polish the prompts.

## Open decisions (ask the user)


- Should **LTX-2.3 HQ** become the default video mode for new projects (instead of `wan5b`)?
- Hostname `neowhite`: the user follows `docs/neowhite-hostname.md` (router reservation + rename + router DNS); the firewall rule for port 8000 is still needed.
- RAM upgrade (2×8 GB → 32 GB, or 64 GB) decides when to try LTX-2.5 locally (MiniMax-H3 now runs on the DGX Spark).
- The second DGX Spark: its URL, and what it serves. Server mode needs a chat model, a vision model, an image model (e.g. Qwen-Image-Edit / FLUX.2) and a TTS model (e.g. Qwen3-TTS) besides H3.
- Cloud video (fal/Replicate) is still selectable per episode in both modes: keep, or hide it too?
- Compare the H3 modes (per shot vs scenes) against LTX-2.3 HQ on the same episode.

## Roadmap / backlog

| Priority | Item | Notes |
|---|---|---|
| Medium | Props sheets | Recurring objects (pendant, car) as reference images, like locations |
| Medium | Multi-person shots still drop a person at times | Regional prompts help; three-person shots are the weak spot |
| High | **Lip-synced dialogue (InfiniteTalk)** | Kijai ComfyUI-WanVideoWrapper; Wan 2.1 I2V 14B Q4 GGUF + InfiniteTalk adapter + wav2vec2; drives mouths from our Kokoro WAVs. Multi variant for 2 speakers |
| Medium | After RAM ≥32 GB: **LTX-2.5** (unsloth Q4_K_M 13.6 GB + Gemma-4 int8 encoder 15.4 GB) | Gated community Gemma-4 GGUF exists (needs a ComfyUI-GGUF patch) |
| Medium | **MiniMax-H3 `ref2va` on the DGX Spark**: first live episode, then compare with LTX-2.3 | Built as `srv_fasth3_omni_nvfp4_qad[_scene]`; timeline guides need base H3 weights (not FastH3) |
| Medium | Two-person shots blend faces | Try Qwen-Image-Edit (references) + Wan VACE (sheets as video refs) and compare |
| Medium | Final length overshoots target when lines are long | Tighten `fit_to_target` or shorten lines in the prompt |
| Low | Wan 2.2 Animate for pose-driven action | Q3_K_M GGUF fits; reference video required |
| Low | n8n phase 6 | Webhook into `/api/projects` + `/run/all` |
| Low | Login/auth if exposed beyond the home LAN | Currently none |

## Hardware constraints

- **GPU RTX 3060 12 GB:** fine for SDXL; video models run partially offloaded.
- **RAM 16 GB is the real ceiling.** One model family at a time, ≤Q4 GGUF. The upgrade path is 32 GB, then 64 GB.
- **Network:** DNS drops now and then; the download script retries and resumes.

## Where things are

- Code, commands, gotchas: [AGENTS.md](../AGENTS.md)
- Claude-specific working rules: [CLAUDE.md](../CLAUDE.md)
- Build history and benchmarks: [PLAN.md](../PLAN.md)
- LAN hostname guide: [neowhite-hostname.md](neowhite-hostname.md)
- Comparison page (example): `http://192.168.0.212:8000/files/351804ef34/compare/index.html`
