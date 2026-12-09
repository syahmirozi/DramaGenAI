# DramaGenAI — Plan

> Build history and benchmarks. Current status, roadmap and decisions: [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md). Agent guide: [AGENTS.md](AGENTS.md) / [CLAUDE.md](CLAUDE.md).

AI short-drama generator (vertical 9:16, ~30–90 s episodes), fully local.

## 1. Environment snapshot (2026-10-18)

| Component | Status | Note |
|---|---|---|
| GPU | RTX 3060 **12 GB** | Drives every model choice below |
| Ollama | `qwen2.5:14b-instruct-q4_K_M`, `qwen2.5vl:7b` | Script writer + vision QC |
| ComfyUI | v0.41.0, **no models, no custom nodes**, no own venv | Needs setup |
| Python with torch | `D:\envs\AnomalyEnv` (torch 2.6 cu124) | Prefer a dedicated ComfyUI venv |
| Node | v22.17 | Frontend + optional n8n via `npx` |
| Docker | Installed, daemon stopped | Optional n8n host |
| ffmpeg | **Not installed** | Required for assembly |

## 2. Architecture

```mermaid
flowchart LR
  UI[Web UI<br/>React + Vite] <-->|REST + WebSocket| API[Backend<br/>FastAPI + job queue]
  API -->|script / shot list JSON| OL[Ollama<br/>qwen2.5:14b]
  API -->|frame QC| VL[Ollama<br/>qwen2.5vl:7b]
  API -->|workflow JSON via /prompt + WS| CU[ComfyUI :8188]
  CU --> IMG[Character sheets<br/>+ keyframes]
  CU --> VID[Image-to-video clips]
  CU --> TTS[Voice lines]
  API --> FF[ffmpeg assembly<br/>subs, BGM, 9:16]
  API --> DB[(SQLite + /projects files)]
  N8N[n8n optional] -.->|webhook trigger / publish| API
```

## 3. Generation pipeline

```mermaid
flowchart TD
  A[Premise + genre + length] --> B[Ollama: story outline]
  B --> C[Ollama: characters + scene/shot list JSON<br/>dialogue, camera, emotion, duration]
  C --> D{User review/edit}
  D --> E[Character reference sheets<br/>lock look per character]
  E --> F[Keyframe per shot<br/>uses character refs]
  F --> G[qwen2.5vl QC<br/>matches prompt? faces ok?]
  G -->|fail| F
  G -->|pass| H[Image-to-video per shot]
  C --> I[TTS per dialogue line]
  H --> J[ffmpeg: trim to line length,<br/>concat, subtitles, BGM, 1080x1920]
  I --> J
  J --> K[Final MP4 + per-shot regenerate]
```

Every stage is resumable and individually re-runnable from the UI (regenerate one shot without redoing the episode).

## 4. Model choices for 12 GB VRAM

| Stage | Option | Quality | Speed (3060, rough) | Notes |
|---|---|---|---|---|
| Keyframes | **SDXL (RealVis/Juggernaut) + IPAdapter FaceID** | Good | ~10–15 s/img | Fast, mature consistency tooling |
| Keyframes | Flux Kontext / Flux dev GGUF Q4 | Better | ~60–90 s/img | Better prompt following, slower |
| Video | **Wan 2.2 TI2V 5B (fp8)** | Good | ~4–8 min / 5 s clip | Best balance on 12 GB |
| Video | Wan 2.x I2V 14B GGUF Q4 | Best | ~15–25 min / clip | Overnight batches only |
| Video | LTX-Video distilled | OK | ~1 min / clip | Drafts / previews |
| TTS | Kokoro-82M | Good | Real-time | English only |
| TTS | F5-TTS (ComfyUI node) | Good + voice clone | Fast | Per-character voices |
| TTS | MMS-TTS `zsm` | Basic | Fast | If Malay is needed |

Bold = proposed default. Exact versions get re-checked at install time (models move fast).
Ollama and ComfyUI share the GPU → backend unloads Ollama (`keep_alive: 0`) before ComfyUI jobs.

## 5. n8n: where it fits

| Approach | Pros | Cons |
|---|---|---|
| **Backend orchestrates, n8n optional** (proposed) | Simple, debuggable, works without n8n | Automations need code or n8n add-on |
| n8n orchestrates everything | Visual workflow editing | Long GPU jobs, retries & file handling are awkward; UI still needs a backend |

Optional n8n uses: scheduled batch generation, "premise list → episodes", auto-post finished videos.

## 6. Project layout

```
DramaGenAI/
  backend/            FastAPI app
    pipeline/         script, images, video, tts, assemble stages
    comfy/            ComfyUI client + workflow templates (API-format JSON)
    prompts/          Ollama prompt templates
  frontend/           React + Vite UI
  workflows/          ComfyUI workflows (editable in ComfyUI)
  n8n/                exported n8n workflows (optional)
  projects/           generated episodes (gitignored)
  scripts/            setup: models download, ComfyUI venv, ffmpeg
```

## 7. Build phases

| # | Phase | Output |
|---|---|---|
| 0 | Setup | ComfyUI venv, custom nodes, models, ffmpeg; smoke test each |
| 1 | Script engine | Ollama → validated JSON story/shot list, editable |
| 2 | Visuals | Character sheets + keyframes via ComfyUI, VL QC loop |
| 3 | Motion + voice | I2V clips + TTS per line |
| 4 | Assembly | ffmpeg 9:16 MP4 with subtitles + BGM |
| 5 | Web UI | Project wizard, storyboard editor, live progress, per-shot regen |
| 6 | n8n (optional) | Webhook + batch/publish workflows |

## 7a. Phase 0 results (2026-10-18) — done

| Item | Result |
|---|---|
| ComfyUI venv | `D:\ComfyUI\venv` (Py 3.13, torch 2.11 cu128); start with `scripts/start_comfyui.ps1` |
| Custom nodes | ComfyUI-Manager, IPAdapter_plus, VideoHelperSuite (FaceID skipped: no insightface needed) |
| Models | `scripts/download_models.py` (uses machine `HF_TOKEN`) — RealVisXL 5, Animagine XL 4, IPAdapter Plus/Plus-Face + ViT-H, Wan 2.2 TI2V 5B + VAE + UMT5 fp8 |
| Backend venv | `backend\.venv` (Py **3.10** — spaCy has no 3.13 wheels), Kokoro on CPU |
| ffmpeg | winget `Gyan.FFmpeg` |
| Ollama JSON | qwen2.5:14b, ~13 s for a short JSON reply |
| SDXL keyframe | 768×1344, 25 steps: **84 s** incl. first model load |
| Wan 2.2 I2V | 704×1280, 49 frames (2 s): **490 s** — too slow for 5 s shots |
| Kokoro TTS | ~3 s lines, near-instant |

Phase 3 must cut video time: test 480×832 + upscale, fewer steps, and a speed LoRA if one exists for TI2V 5B; LTX as draft mode.

## 7b. Phase 1 results (2026-10-18) — done

```mermaid
flowchart LR
  P[Premise] --> O[Outline call<br/>characters + 6-10 beats]
  O --> C1{checks}
  C1 -->|issues fed back, max 3| O
  C1 --> S[Shot-list call<br/>follows beats]
  S --> C2{checks}
  C2 -->|issues fed back, max 3| S
  C2 --> B[build_story<br/>ids, voices, durations,<br/>named chars added]
  B --> F[fit_to_target] --> J[(project.json)]
```

| Item | Detail |
|---|---|
| Code | `backend/app/` — `schemas.py`, `storage.py`, `ollama_client.py`, `pipeline/script.py`, `jobs.py`, `main.py`, `cli.py`, `prompts/*.md` |
| Checks | 2-4 chars, every character in a beat, 2-4 scenes, shot count, real `motion`, rich `visual`, valid speakers |
| API | `GET/POST /api/projects`, `GET /api/projects/{id}`, `PUT …/story` (user edits), `POST …/script` (job), `GET /api/jobs[/{id}]`, `WS /ws/jobs`, `GET /api/health` |
| Jobs | Single worker (GPU is shared); 409 if the project already has a job running |
| Tests | `backend/tests` — 11 passing (fake LLM) |
| Real run | 60 s script in ~1.5–4 min (retries included), ~60 s total |
| Run | `cd backend; .venv\Scripts\uvicorn app.main:app --port 8000` or `python -m app.cli "premise" --seconds 60` |

Known limits: qwen2.5:14b writes serviceable but plain drama; `motion` sometimes lacks a camera move. Users can edit in the UI (Phase 5).

## 7c. Phases 2–5 results (2026-10-18) — done

```mermaid
flowchart LR
  S[Script] --> V[Voices<br/>Kokoro CPU]
  S --> P[Portraits<br/>SDXL]
  P --> K[Keyframes<br/>SDXL + IPAdapter face,<br/>masks per person]
  K --> Q{qwen2.5vl QC<br/>score < 6?}
  Q -->|retry ≤2, keep best| K
  Q --> M{video mode}
  M -->|wan| C[Wan 2.2 clips<br/>≤3 s, 480x864]
  M -->|kenburns| A
  C --> A[ffmpeg: 1080x1920,<br/>voices, subtitles, music]
  V --> A
```

| Item | Detail |
|---|---|
| New code | `comfy_client.py`, `workflows.py`, `pipeline/{visuals,voice,motion,assemble,runner,common}.py`, `frontend/` (React + Vite) |
| Wan benchmark (2 s clip) | 704×1280 fp16 20 st **490 s** → 480×864 fp16 20 st 223 s → fp8 20 st 180 s → **fp8 12 st 100 s** (default; similar quality) |
| GPU sharing | ComfyUI models freed before Ollama calls; Ollama unloaded before ComfyUI work |
| Real run, 30 s drama, pan/zoom mode | **~22 min** end to end (script 4 min, 12 keyframes + QC + retries, voices, MP4 38.5 s) |
| Wan mode | ~3 min per shot → a 12-shot episode adds ~40 min |
| UI | Project list, new-drama form, pipeline buttons with live progress + cancel, storyboard (edit visual/motion/lines, per-shot ↻ image/clip/voice), script view, characters (edit look/voice, ↻ portrait), output player, music upload |
| Tests | 17 passing, incl. a real ffmpeg assembly |
| Run | `scripts\start_all.ps1` → http://127.0.0.1:8000 |

Known limits:
- Two-person shots sometimes blend faces (IPAdapter masks help but aren't perfect).
- The QC model is lenient and sometimes says "collage" for side-by-side compositions.
- No music generation: upload a track per project.
- Final length runs over the target when voice lines are longer than estimated (30 s target → 38.5 s).

## 7d. Video models, phone access, ChatGPT option (2026-10-18)

| Mode | Model / files | 4 s clip on RTX 3060 + 16 GB RAM | Notes |
|---|---|---|---|
| `kenburns` | ffmpeg pan/zoom | seconds | No AI motion |
| `wan5b` | Wan 2.2 TI2V 5B fp8, 12 steps, 480×864@24 | ~4 min (capped at 3 s) | Lots of motion, identity drifts |
| `wan14b` | Wan 2.2 I2V A14B GGUF Q4_K_S ×2 + Lightning 4-step LoRAs, 480×864@16 | ~8 min | Best action + face consistency; partially offloaded to RAM |
| `ltx23` | LTX-2.3 distilled **Q4_K_M** GGUF + Gemma-3 12B Q4 GGUF; stage 1 at 288×512 (8 steps) → x2 latent upscale → stage 2 refine (3 steps) = **576×1024@24** | ~6.5–7.7 min | Sharpest, with sound (not yet mixed into the final cut). Old Q3 single-stage (480×864) took ~5.5 min |

- Compare page: `python -m app.compare <project> --shots s05,s06,s12 --seconds 4` → `/files/<project>/compare/index.html`.
- Downloads: `scripts/download_models.py wan14b ltx23` (retries; Xet disabled because transfers stalled here).
- Character motion research: best next step for dialogue is **InfiniteTalk** (Kijai WanVideoWrapper, lip-sync from our WAVs); **Wan 2.2 Animate** for pose-driven action.
- Phone UI + LAN: backend on 0.0.0.0:8000; firewall rule and hostname guide in `docs/neowhite-hostname.md`.
- Script writer: Settings → local Ollama or OpenAI API key (ChatGPT models).
- Windows services: `scripts/install_services.ps1` (Servy, run as admin).

## 7e. Series, Analytics, Publish + shadcn UI (2026-10-19)

Built with 4 parallel sub-agents against a shared contract (schemas, storage, metrics, typed `api.ts` written first).

- **Series:** `projects/<sid>/series.json` (title, logline, synopsis, storyline = per-episode plan, characters, cover) + `episodes/epNN/` (project id `<sid>-epNN`, a normal Project). Bible written by the LLM in one call (≤12 episodes) or chunks of 8; `extend` adds more. Episode scripts get the bible, a recap of earlier episodes, this episode's plan and the next one (setup only); characters and voices come from the series, portraits are generated at series level and copied in. Cover: SDXL 768×1344 + up to 2 lead face refs, or upload.
- **Analytics:** `data/metrics.jsonl` (job records + per-step model/seconds from every stage), backfilled with `compare/results.json` benchmarks. Endpoints for summary, events, models, inventory, system (VRAM/RAM, Ollama loaded models), service logs (tail, search, secrets redacted).
- **Publish:** per-episode readiness checks, metadata (title/caption/hashtags), trim, intro card (cover + "EP n") and outro card → `publish/<ts>.mp4`; SRT export; series package zip; cleanup moves unreferenced files to `.trash/` (restore / empty).
- **UI:** Tailwind v4 + shadcn/ui (dark, pink primary), bottom dock (Series · Analytics · Publish · Settings), hash routes, Analytics/Publish lazy-loaded. Old `ProjectView.tsx`, `SettingsView.tsx`, `useJobs.ts`, `styles.css` are unused.
- Live smoke (qwen2.5:14b): bible for 6 episodes 117 s (1 attempt); episode outline 28–55 s; shot list 258–358 s (3 attempts, same as standalone, `shots.md` unchanged).
- Clip benchmarks now visible in Analytics: wan5b 242 s, ltx23_q3 328 s, ltx23 426 s, wan14b 488 s per clip.
- Tests: 63 passing (series 15, insights 9, publish 9).

## 7f. Keyframe collages fixed + cloud video providers (2026-10-22)

**Problem (Fate's Mirror, anime):** about half of the 62 keyframes were stacked manga panels (2–4 frames on top of each other), so the video models animated several "shots" in one clip. qwen2.5vl noticed ("collage of four frames") but still scored some 7/10, so they were kept.

- **Cause:** IPAdapter Plus-Face ran from step 0 over the whole 768×1344 canvas. On a tall frame with a close-up, the face embedding was applied everywhere and the model filled the height with more faces. Animagine's negative prompt had no panel tags.
- **A/B, same seeds** (6 bad shots × 2 seeds, `projects/7ce8c6a6bf/episodes/ep01/kf_test/index.html`):

  | Variant | Collages |
  |---|---|
  | A: old settings | 9/12 |
  | B: + panel negatives | 4/12 |
  | C: B + IPAdapter `start_at` 0.3 (**shipped**) | 0/12 |
  | D: C with IPAdapter Plus (whole look) | 0/12 |

  C and D look about the same; with C, outfits follow the prompt better (Ash's red shirt + green cape). Two-person shots still blend skin/outfits between people.
- **Fix:** `KF_REF_START = 0.3` (IPAdapter joins after the text has set the composition), `PANEL_NEGATIVE` tags for both styles, a pixel seam detector (`visuals.panel_seam`: a row whose jump spans the width while nearby rows are smooth; on the 62 old frames it separated collages (≥22) from single frames (≤18) perfectly) that re-rolls a collage right away (`PANEL_RETRIES = 2`, no VLM swap), and a `panels` count in the VLM QC that caps the score at 2.
- Still open: multi-person shots often drop a person; characters drift from the design (see Roadmap).

**Cloud video providers:** `cloud_video.py`. fal.ai queue API (one key for Seedance 2.0, Kling 3.0 Pro / 2.5 Turbo, Veo 3.1 Fast, Hailuo 02) and Replicate predictions API. OpenArt has no public API (it only has chat connectors). Keyframe sent as a JPEG data URI; result MP4 downloaded without the key. Custom endpoints can be added in Settings (model id, image input name, lengths, duration format, extra JSON). Per-job budget (default $5) is checked against the estimate before the first request; cancelling a job cancels the provider request. `video_mode` is now any registered key (strict on requests, lenient on stored projects). `GET /api/video-models` feeds every picker. Compare works with cloud keys too (`--models ltx23,fal_kling3`).

## 7g. Reference sheets: characters, looks, locations (2026-10-22)

Idea from a micro-drama workflow video (OpenArt "Microdrama Kit"): build every character, outfit and place once as a reference sheet and attach it to every shot.

- **Sheets** (`pipeline/sheets.py`): per character look a face close-up (identity anchor, also the portrait), a full-body front view rendered with the face as IPAdapter ref, a back view with the front as IPAdapter Plus ref, and a side-by-side composite. **Looks** = outfit/age variants (flashback outfit, Leon as a toddler) chosen per scene.
- **Tags:** one LLM call turns appearance/wardrobe/location text into short image-model tags (Danbooru-style for anime); falls back to the description phrases.
- **Keyframes:** a short global prompt (count tags, shot type, action, location tags) + one region prompt per person in their strip (`ConditioningSetMask`), face IPA from the sheet face and outfit IPA (Plus, 0.35) from the sheet front, both from 30% of the steps.
- **QC:** qwen2.5vl also gets each person's front view and lists who is off-model; that caps the score below the retry threshold.
- **Prototype (Fate's Mirror s08, Rafaela + Ash, same seeds):** old prompts swapped skin/hair/outfit colours between the two; with region prompts both match their sheets. Page: `projects/7ce8c6a6bf/episodes/ep01/sheet_test/`. Solo shots (s09) now wear the sheet outfit (red shirt, leather armor, green cape). **Weak spots:** adult + toddler in one medium shot (s16) merges into one person wearing the toddler's overalls; three-person shots (s14) drop the smallest person. Both are next on the list (mask sizes by age/shot type, or the cloud scene mode with real reference inputs).
- Locations: matched by normalized scene name into `series.locations`, tags + an empty wide plate (`locations/<id>_<seed>.png`). Series UI: Characters (sheet strip, tags, looks) and Places tabs; the script editor picks a look per character per scene.

## 7h. Cloud scene mode (2026-10-23, not live-tested yet)

The second half of the video's workflow: generate a whole scene per request with the sheets attached, and let the model speak the dialogue.

- `pipeline/scene_clips.py`: scenes split into chunks of ≤15 s (whole-second shot windows). **Kling 3 Pro** (`fal_kling3_scene`): start image = the chunk's first keyframe, each person an `element` (frontal = sheet face, references = front/back), one `multi_prompt` entry per shot, names replaced by `@ElementN`, lines as `@Element1 says (angry): "…"`. **Seedance 2.0 reference-to-video** (`fal_seedance2_scene`): ≤9 `image_urls` (opening keyframe, each person's front view, location plate) and one prompt with `Shot n (a-bs)` timings.
- Images go to fal storage (`rest.fal.ai/storage/upload/initiate?storage_type=gcs`, same as the official client) instead of data URIs; inline fallback if the upload fails.
- Shots keep `clip`, `clip_offset_s`, `clip_audio`; assembly cuts each window and mixes the clip's sound instead of Kokoro (lines stay as subtitles). Budget is checked per job before any request.
- Schemas checked against fal's OpenAPI (2026-10-23). Mocked tests only; first live run is pending the user's go-ahead.

## 7i. Video editor on the Publish page (2026-10-23)

- Assembly also writes `output/<ts>.clean.mp4` (same cut, no burned subtitles) and `<ts>.captions.json`; output lists and cleanup treat them as part of the output.
- `editor.py` + `Project.edit`: clips (source in/out, speed 0.25–4x, filter preset, transition into the clip, freeze on the last frame, mute) and texts (caption / gold title / name tag / big centre; top/middle/bottom/lower third). Render: one normalized 1080×1920@24 segment per clip, then `xfade` + `acrossfade` (fade, crossfade, white flash, slides, zoom) or `concat` for cuts, then ASS for texts and the dialogue captions mapped through cuts and speed. The result becomes `publish.source`; the SRT export follows the edited cut.
- UI (`VideoEditor.tsx`): sequential preview (speed, freeze, CSS filter approximation, text/caption overlays), clip timeline, split at playhead, reorder, duplicate, delete, trim/speed/filter/transition/freeze inspector, text editor, save/reset/render.
- Default edit = one clip per shot of the latest assembled cut.

## 7j. Inference servers: vLLM on DGX Spark (2026-12-07)

The user has two DGX Sparks running vLLM / vLLM-Omni on the LAN (first one: `http://192.168.0.201:8000/v1`, vLLM 0.34.0, serving `FastVideo/FastH3-Omni-NVFP4-QAD`).

- **Settings → Inference servers** (`settings_store.InferenceServer`): name, URL (`http://` and `/v1` added), optional key (masked like the others). **Test** lists `/v1/models` and sends a 1-token chat request to each model: the ones that answer are chat models, the rest can be switched on as video models.
- **Language models** (`llm.py`): script writer = this PC (Ollama) / OpenAI / a chat model on a server; keyframe check = this PC (qwen2.5vl) / a vision model on a server. `OpenAIChat` sends the QC images as `image_url` parts. With a remote checker, SDXL stays loaded between keyframe rounds (no `comfy.free()`).
- **Ollama only when used** (`ollama_service.py`): if neither role uses local Ollama, the API stops `DramaGen-Ollama` and sets it to manual start (`sc.exe`, the API runs as LocalSystem); switching back sets it to automatic and starts it. Also applied when the API starts. Fallback for a hand-started API: `scripts\set_ollama_service.ps1 -Mode Off|Auto` (admin). Every `Ollama().unload()` now goes through `llm.free_local()`, which skips Ollama when unused and tolerates it being stopped.
- **Video on servers** (`cloud_video.py`, provider `"server"`): OpenAI-style `/v1/videos` job with multipart uploads → poll `/videos/{id}` → download `/videos/{id}/content`; cancelling a job sends `DELETE`. Enabled models become modes (`srv_<model>`); one model enabled on several servers = one mode whose clips/scene chunks render in parallel, one per server (`run_pool`). No budget (free).
- **MiniMax H3 / FastH3 Omni** (Ref2VA only): `size=768x1344` (short edge must be 768), `seconds` 4–15, `extra_params={"task":"ref2va"}`, references as repeated `input_references`, called "Picture 1.." in prompts. Two modes: per shot (keyframe as Picture 1) and **scenes** (`h3_ref` adapter: opening keyframe, each person's sheet front, location plate, timed shots with spoken lines; the clip's sound replaces Kokoro like the cloud scene modes).
- Found while testing: timeline guides (pin the keyframe as frame 0) are rejected on FastH3 ("require base H3 weights"), so per-shot clips follow the keyframe as a reference, not exactly. Other vLLM-Omni video models get a generic first-frame preset (`input_reference`, 720×1280).

| Benchmark (DGX Spark, FastH3-Omni NVFP4 QAD) | Result |
|---|---|
| 4 s, 768×1344, 1 reference | 256 s, 96 frames @24, H.264 + 32 kHz stereo AAC |
| 5 s, earlier jobs on the server | 255–455 s |

## 7k. Desktop app: local or server for every model (2026-12-08)

- **No more Windows services.** `desktop/` is a Tauri v2 shell: it starts `python -m app.desktop` (backend venv), shows a splash until `/api/health` answers, opens the UI, and on close calls `/api/runtime/shutdown` and kills the backend tree. Build: `build.cmd` (tests → UI → NSIS installer). The debug shell compiles (Rust 1.97, tauri 2).
- **Startup choice** (`runtime.py`, `StartupPage.tsx`): local starts Ollama + ComfyUI as child processes (reuses one already listening, never stops what it didn't start; logs in `logs/`); server starts nothing and lists what's missing (a model per role, a video model, servers that don't answer). "Ask every time" can be turned off; the remembered mode then starts with the API.
- **Every stage follows the mode:** scripts/tags (`llm.script_llm`), keyframe check (`llm.vision_llm`), sheets (face → front with the face as Picture 1 → back with the front as Picture 1), keyframes (sheet fronts + location plate as Pictures), plates, cover (`server_media.image`: `/v1/images/generations` or `/v1/images/edits`), voices (`server_media.speech`: `/v1/audio/speech`, emotion as `instructions`, Kokoro voices mapped by position onto server voices per gender), video (local models only in local mode, server models only in server mode).
- **Workspace folder** setting (projects location; env `DRAMA_PROJECTS_DIR` still wins), LAN access toggle, local engine paths.
- Removed: the OpenAI script writer (saved key kept), `ollama_service.py`, Servy install/deploy scripts. `scripts/uninstall_services.ps1` removes the old services and no longer restores the Ollama tray app.
- Live on the Spark (now serving base `MiniMaxAI/MiniMax-H3`): image and speech endpoints return clear errors ("does not support image generation" / "Speech API") until those models are deployed. Base H3 per-shot uses `fl2va` (keyframe = first frame); a 4 s fl2va job ran far longer than FastH3 (50 steps vs 8), see below.

## 7l. Claude + this PC: a third mode (2026-12-08)

- **Mode `claude`** (`settings_store.Mode`): the Claude Code CLI writes scripts, series bibles, episode scripts and visual tags, and runs the keyframe check; ComfyUI (SDXL sheets/keyframes/plates/cover, Wan 2.2 5B/14B, LTX-2.3) and Kokoro stay on this PC. `runtime.start("claude")` starts only ComfyUI, stops an Ollama the app started, and checks `claude --version` + `claude auth status`.
- **`claude_client.ClaudeCli`**: one `claude -p` per request, `--input-format/--output-format stream-json --verbose`, `--json-schema` (answer read from `structured_output`), `--tools ""`, `--setting-sources ""`, `--no-session-persistence`, cwd `data/claude_cwd` (no CLAUDE.md), `CLAUDECODE` env stripped. QC images go in as base64 image blocks. Run in a thread (`subprocess.run`), so it works on any event loop.
- `settings_store.on_pc(mode)` replaces `mode == "local"` for "media on this PC" (video modes, the server-model guard). Settings → Claude Code: script model, keyframe-check model, effort, CLI path, **Test** (status + one tiny request per model).

| Live test (Sonnet, subscription login) | Result |
|---|---|
| Script, 45 s target (outline + shot list) | 29 s, 13 shots, both passes valid on the first try, ~$0.06 list price |
| Keyframe check, frame + 2 reference sheets | 7 s, flagged an off-model outfit, ~$0.03 list price |

## 7m. Local reference models, voices, sound, startup installs (2026-12-08/09)

- **Qwen-Image-Edit-2511** (Q4_0 GGUF + Qwen2.5-VL Q4 GGUF encoder + 4-step Lightning) as the alternative local image model (`settings.local.image_model`), on the server-mode reference path (max 3 pictures). **Wan 2.1 VACE 14B** (Q4_K_S + lightx2v) as video mode `vace`: keyframe pinned as frame 0, sheet fronts stitched as the reference image.
- **Data folder** (`home.py`), **multi-URL servers** (one model per vLLM port; each model remembers its URL).
- **Startup check + installs** (`provision.py`): groups in `models_manifest.py`; resumable HF downloads (`.part` + Range), ComfyUI nodes (git + pip in the ComfyUI venv, before ComfyUI starts), the audio engine via uv (Python 3.10 + torch cu128 + Kokoro + qwen-tts 0.1.1, which pins transformers 4.57 — hence its own venv), Ollama pulls.
- **Voices:** `voice_style` from the script LLM → Qwen3-TTS VoiceDesign sample per character → Qwen3-TTS Base clone per line. Server mode: optional voice-design role + clone TTS; Higgs TTS 3 gets `<|emotion:x|><|style:y|>` from the line's emotion. vLLM-Omni clone fields: `task_type`, `ref_audio` (data URL), `ref_text`.
- **Sound stage:** ACE-Step 1.5 turbo AIO (template settings: shift 3, 8 steps, cfg 1) score; HunyuanVideo-Foley fp8 via phazei's nodes, speech/music in the negative prompt, mixed at 0.5 under dialogue (1.6) over music (0.12).
- Found: the torch cu128 wheel download timed out once on this connection; uv now gets a 600 s timeout + retries.

**Live test, Claude + this PC (2026-12-09), series 8b722befd5 "The Maid's Blood Debt", EP1 (9 shots, 29 s):**

| Step | Result |
|---|---|
| Startup install | audio engine venv 11 min (torch cu128 + Kokoro + qwen-tts via uv); Qwen3-TTS models resumed after restarts; Foley node cloned + loaded; corrupt file caught by size (two writers) |
| Series bible (Claude Sonnet) | 21 s, 3 characters with distinct `voice_style` |
| Episode script (Claude) | 26 s, 9 shots, first try |
| Sheets (SDXL) | 13.5 min for 3 characters |
| Voice design (Qwen3-TTS VoiceDesign) | first 468 s (model load while ComfyUI held RAM), then 28–35 s per character; ~10 s samples |
| Lines (Qwen3-TTS Base clone) | 7–10 s per line warm (first 130 s); narrator Kokoro |
| Keyframes (SDXL) + Claude QC | 40–250 s per frame (RAM pressure); Claude QC 5–6 s per frame and strict: 1–3/10 (blended people, missing props); best of 3 still 2–3 |
| Qwen-Image-Edit Q4_0, 3 refs @1 MP | never finished step 1 in 10 min: 16 GB RAM paging (2300 pages/s). Now Q3_K_S + 0.3 MP reference latents |
| VACE 14B, 4 s @480×864, 6 steps | 901 s (another app held 2.3 GB VRAM); two distinct people, steady background |

Crash (04:53): interrupting LTX-2.3 and freeing it, then loading Qwen-Edit in the same ComfyUI pushed it to 48.6 GB virtual memory; Windows ran out (16 GB RAM + 17 GB pagefile). Afterwards WMI hung, and with it every Python 3.13 torch import (platform.machine() asks WMI), so ComfyUI hung at start with no log. The app now detects that (`runtime._wmi_ok`) and points at `scripts/restart_wmi.ps1`.

After the crash (WMI recovered on its own), Qwen-Image-Edit Q3_K_S with 0.3 MP reference latents: **85–105 s per keyframe**, first 195 s (load). Same shot, SDXL vs Qwen: SDXL gave one posed woman with the two characters' clothes blended; Qwen gave both characters in costume, mid-slap, shattered cup on the marble. Claude QC 1–3 (SDXL) → 3–6 (Qwen).
- Sheets matter for Qwen: the SDXL-made sheet showed a white blouse while the wardrobe said grey maid uniform, so every Qwen frame was "off-model vs reference". Sheets re-made with Qwen (~4.5 min per character) match the wardrobe; after that QC notes are about staging and props only (duplicate jade halves, wrong skyline, extra person, one distorted body).
- Bug found: an episode never took a regenerated series sheet (`own_face` treated any copied sheet as the episode's own look). Fixed: a sheet whose files also exist at series level is a copy.
- ACE-Step score: 35 s of music in 198 s (incl. load). Video on two 2-person shots, 4 s @480×864: VACE 876–901 s, Wan 2.2 14B 735–915 s (another app held 2.3 GB VRAM); LTX-2.3 ran at 294 s/step and was stopped.

**EP1 finished end to end (Claude + this PC):** 33.4 s, 1080×1920, voices + Foley + ACE-Step score + subtitles (mean −22 dB, peak −0.5 dB). VACE clips 476–814 s each (9 clips ≈ 90 min), Foley ~40 s per clip warm (first 404 s), score 94 s, assembly ~1 min. Characters hold across shots; Maya reads much younger than 26 (her Qwen sheet already did), one shot puts the phone in the wrong hand, the skyline is Shanghai.

**Server music (2026-12-09):** optional "music" role for the server modes: ACE-Step 1.5's own API server (not vLLM: `python -m acestep.api_server`, port set to 8005 so it doesn't clash with TTS on 8001), `POST /release_task` → poll `/query_result` → `GET /v1/audio`. Its `/v1/models` wraps the list (`data.models[].name`); the server test reads that too. Foley stays on this PC (H3 clips carry their own sound). Not live-tested yet.

16 GB RAM lessons: an idle audio engine (~4 GB) doubled SDXL keyframe times → the app now stops it before ComfyUI work; ComfyUI needed > 240 s to start under load → 600 s limit.

## 7n. Formats: ads, documentaries, narrated stories (2026-12-09)

- `format` on series/projects: `drama` (unchanged), `ad`, `documentary`, `story`. Per format a system prompt + a rules block appended to every script prompt (`pipeline/formats.py`, `prompts/system_*.md`, `prompts/format_*.md`); checks follow the format (cast 0-3 for ads, narration in ≥60% of shots, product in ≥⅓ of ad shots).
- Ads: `AdBrief` + uploads (`/api/series/{sid}/brief/{photo|logo}`, `/api/projects/{pid}/brief/…`); product shots use the first photo as a reference picture; assembly adds a 3 s end card (blurred product photo, logo, brand + product, CTA).
- Live (Claude Sonnet, scripts only): ad 30 s → 8 shots, 4 with the product, CTA in the last line, 22 s to write. Horror story 60 s first came out 133 s (16 shots × ~22 words) → narrated formats now get ~5.5 s shots and a word budget (2.6 words/s × 0.85, checked at +25 %): 64.9 s. Documentary (Pantheon) 61.8 s, facts only from the notes.
- Horror/mystery/urban-legend score tags; ads and documentaries get their own default score.

## 8. Decisions

| Topic | Decision |
|---|---|
| Dialogue language | English (Kokoro default, F5-TTS for cloned voices) |
| Visual style | Selectable per project: realistic (SDXL realistic checkpoint) or anime (SDXL anime checkpoint) |
| Video default | Wan 2.2 TI2V 5B; LTX kept as optional "draft" mode later |
| n8n | Phase 6, optional |
| Build mode | Inline |
