// Typed client for the DramaGenAI API. Mirrors backend/app/schemas.py and the routers.

export type Style = "realistic" | "anime";
/** "kenburns", a local ComfyUI model, a model on an inference server or a cloud model key;
 * the live list comes from GET /api/video-models. */
export type VideoMode = string;

export interface VideoModeInfo {
  key: VideoMode; label: string; kind: "pan" | "local" | "server" | "cloud"; hint: string;
  provider?: "fal" | "replicate" | "server" | null; usd_per_s?: number | null; available: boolean; audio: boolean;
  scene?: boolean;     // one clip per scene, sheets as references, dialogue spoken by the model
  servers?: string[];  // kind "server": labels of the servers it renders on (in parallel)
}

/** Shown until the live list has loaded. */
export const VIDEO_MODES: VideoModeInfo[] = [
  { key: "kenburns", label: "Pan/zoom", kind: "pan", hint: "fastest, no AI motion", available: true, audio: false },
  { key: "wan5b", label: "Wan 2.2 5B", kind: "local", hint: "AI motion, ~4 min/shot", available: true, audio: false },
  { key: "wan14b", label: "Wan 2.2 14B", kind: "local", hint: "best motion, ~8 min/shot", available: true, audio: false },
  { key: "ltx23", label: "LTX-2.3", kind: "local", hint: "AI motion + sound, ~7 min/shot", available: true, audio: true },
  { key: "vace", label: "Wan 2.1 VACE 14B", kind: "local", hint: "keyframe + character sheets", available: true, audio: false },
];

export const GENRES = ["romance", "revenge", "CEO romance", "family drama", "werewolf romance", "thriller", "horror", "comedy", "fantasy"];

/** What is made: the format changes the writer's brief, the checks, product references and the ad end card. */
export type Format = "drama" | "ad" | "documentary" | "story";
export const FORMATS: { key: Format; label: string; hint: string; genres: string[] }[] = [
  { key: "drama", label: "Short drama", hint: "Characters, dialogue, hook and cliffhanger", genres: GENRES },
  { key: "ad", label: "Ad / promotion", hint: "Your product (photos as references), voice-over, end card with logo + call to action",
    genres: ["product launch", "lifestyle", "tech", "food & drink", "beauty", "fashion", "app", "local business"] },
  { key: "documentary", label: "Documentary", hint: "Narrator + B-roll; facts only from your premise and notes (check them)",
    genres: ["history", "nature", "science", "true crime", "biography", "travel", "technology"] },
  { key: "story", label: "Narrated story", hint: "One storyteller in the first person, e.g. a horror story",
    genres: ["horror", "mystery", "urban legend", "thriller", "true story", "fantasy"] },
];
export const formatLabel = (f?: Format | null) => FORMATS.find((x) => x.key === (f ?? "drama"))?.label ?? "Short drama";
/** Ads: what is advertised; photos/logo are uploaded files (series folder, or the project folder when standalone). */
export interface AdBrief {
  product: string; brand: string; description: string; selling_points: string; audience: string; cta: string;
  photos: string[]; logo?: string | null;
}
export const EMPTY_BRIEF: AdBrief = { product: "", brand: "", description: "", selling_points: "", audience: "", cta: "", photos: [], logo: null };

export const VOICES = ["af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky", "bf_emma",
  "am_michael", "am_adam", "am_fenrir", "am_puck", "bm_george", "bm_lewis"];

// ---------- story / project ----------

export interface Character {
  id: string; name: string; gender: "female" | "male"; age: number; role: string;
  personality: string; appearance: string; wardrobe: string; voice: string;
  portrait?: string | null; portrait_seed?: number | null; introduced_in?: number | null;
  body_tags?: string; outfit_tags?: string;
  sheet?: Partial<Record<SheetView, string>>; sheet_seed?: number | null;
  looks?: Look[];
  voice_style?: string;                 // how they sound (the voice design prompt)
  voice_sample?: string | null;         // designed sample every line is cloned from
  voice_text?: string | null;
}
export type SheetView = "face" | "front" | "back" | "sheet";
/** Outfit/age variant of a character with its own reference sheet ("default" = the character's own wardrobe). */
export interface Look {
  id: string; name: string; wardrobe: string; appearance?: string | null;
  body_tags?: string; outfit_tags?: string; sheet?: Partial<Record<SheetView, string>>; sheet_seed?: number | null;
}
/** A place reused across scenes; the plate is an empty wide shot. */
export interface Location {
  id: string; name: string; description: string; tags: string; plate?: string | null; plate_seed?: number | null;
}
export interface Line { character_id: string; text: string; emotion: string; audio?: string | null; audio_s?: number | null }
export interface Shot {
  id: string; shot_type: string; characters: string[]; visual: string; motion: string;
  dialogue: Line[]; duration_s: number; keyframe?: string | null; keyframe_seed?: number | null;
  qc_score?: number | null; qc_notes?: string | null; clip?: string | null; clip_seed?: number | null; clip_model?: string | null;
  clip_offset_s?: number | null; clip_audio?: boolean; sfx?: string | null;   // scene clips: window start, model-spoken dialogue
  product?: boolean;   // ads: the product is in frame
}
export interface Scene {
  id: string; location: string; time_of_day: string; mood: string; shots: Shot[];
  location_id?: string | null; looks?: Record<string, string>;   // character id -> look id
}
export interface Story {
  title: string; logline: string; synopsis: string; hook: string; twist: string; cliffhanger: string;
  beats: string[]; characters: Character[]; scenes: Scene[];
}
export interface PublishMeta {
  title: string; caption: string; hashtags: string[]; source?: string | null;
  trim_start: number; trim_end: number; intro_card: boolean; outro_card: boolean; outro_text: string;
  thumbnail?: string | null; final?: string | null; ready: boolean;
}
export interface Project {
  id: string; premise: string; genre: string; style: Style; target_seconds: number; video_mode: VideoMode;
  created_at: string; updated_at: string; story?: Story | null; music?: string | null; output?: string | null;
  series_id?: string | null; episode_number?: number | null; publish: PublishMeta;
  format?: Format; brief?: AdBrief | null;
}
export interface ProjectCreate {
  premise: string; genre: string; style: Style; target_seconds: number; video_mode: VideoMode;
  format?: Format; brief?: AdBrief | null;
}

// ---------- series ----------

export interface EpisodePlan { number: number; title: string; synopsis: string; cliffhanger: string }
export interface SeriesCreate {
  premise: string; genre: string; style: Style; episode_count: number; episode_seconds: number; video_mode: VideoMode;
  format?: Format; brief?: AdBrief | null;
}
export interface Series extends SeriesCreate {
  id: string; created_at: string; updated_at: string;
  title?: string | null; logline: string; synopsis: string;
  characters: Character[]; storyline: EpisodePlan[];
  cover?: string | null; cover_seed?: number | null; cover_prompt?: string | null;
  locations?: Location[];
}
export interface EpisodeSummary {
  id: string; number: number; title: string; video_mode: VideoMode; has_script: boolean;
  shots: number; keyframes: number; clips: number; voices: number; duration_s: number;
  output?: string | null; publish_final?: string | null; ready: boolean; updated_at: string;
}
export interface SeriesDetail extends Series { episodes: EpisodeSummary[] }
export type SeriesUpdate = Partial<Pick<Series,
  "title" | "logline" | "synopsis" | "genre" | "style" | "episode_count" | "episode_seconds" | "video_mode" |
  "characters" | "storyline" | "cover" | "cover_prompt" | "locations" | "brief">>;
export type SeriesStage = "outline" | "portraits" | "cover" | "extend" | "locations" | "tags" | "voices";
export interface SeriesRunRequest {
  char_ids?: string[];        // portraits: only these characters (default look)
  looks?: [string, string][]; // portraits: (character id, look id) sheets instead
  loc_ids?: string[];         // locations: only these plates
  prompt?: string;            // cover: custom prompt (default: built from the bible)
  use_characters?: boolean;   // cover: feed lead portraits through IPAdapter
  count?: number;             // extend: how many episode plans to add
}
export interface EpisodeCreate { number?: number; video_mode?: VideoMode; target_seconds?: number }

// ---------- jobs ----------

export type JobStatus = "queued" | "running" | "done" | "error" | "cancelled";
export interface Job {
  id: string; project_id: string; kind: string; status: JobStatus;
  message: string; progress: number; error?: string | null; created_at: string;
}
export type Stage = "script" | "portraits" | "keyframes" | "voices" | "voice_design" | "clips" | "sound" | "assemble" | "all";

// ---------- settings ----------

export type CloudProvider = "fal" | "replicate";

/** Remote image-to-video endpoint (mirrors schemas.CloudVideoModel). */
export interface CloudVideoModel {
  key: string; label: string; provider: CloudProvider | "server"; endpoint: string; servers?: string[];
  image_field: string; durations: number[];
  duration_field?: string | null; duration_fmt: string; negative_field?: string | null; seed_field?: string | null;
  extra: Record<string, unknown>; usd_per_s: number; audio: boolean; hint: string; prompt_prefix?: string;
  scene_adapter?: "kling3" | "seedance2_ref" | "h3_ref" | null; max_scene_s?: number;
}

/** The user's own OpenAI-compatible server (vLLM, vLLM-Omni …); the key is never returned. */
export interface InferenceServer {
  id: string; label: string; base_url: string; key_set: boolean; key_hint?: string | null;
  extra_urls: string[];    // more roots on the same machine (vLLM serves one model per port)
  model_urls: Record<string, string>;  // model -> the URL that serves it (last test)
  models: string[];        // from the last connection test
  chat_models: string[];   // answered a chat request: scripts / keyframe check
  video_models: string[];  // enabled as video modes
  voices: string[];        // TTS speakers the server lists
}
export interface ServerUpdate {
  id?: string; label: string; base_url: string; extra_urls?: string[]; api_key?: string;
  models?: string[]; chat_models?: string[]; video_models?: string[]; voices?: string[];
}
/** Where every model runs, chosen at startup: this PC (Ollama + ComfyUI + Kokoro), Claude + this PC
 *  (Claude Code CLI for text and the keyframe check, ComfyUI + Kokoro for media) or your servers. */
export type Mode = "local" | "server" | "claude" | "claude_server";
/** Images, video and voices on this PC (ComfyUI + audio engine) vs on the inference servers. */
export const onPc = (m?: Mode) => m === "local" || m === "claude";
export const onServer = (m?: Mode) => m === "server" || m === "claude_server";
export const claudeText = (m?: Mode) => m === "claude" || m === "claude_server";
/** GET /api/comfy/detect: ComfyUI on this PC (running ones by URL, installs with main.py + Python). */
export interface ComfyFound { kind: "running" | "git" | "portable" | "desktop" | "comfy-cli"; dir?: string | null; python?: string | null; url?: string | null }
/** GET /api/servers/needs: each server job of the mode, and the serve command when a model is missing. */
export interface ServerNeed {
  role: string; label: string; required: boolean; state: "ok" | "pick" | "missing" | "stale";
  assigned?: string | null; candidates: string[];
  suggestions: { model: string; note: string; command: string; documented: boolean }[];
}
export type Effort = "low" | "medium" | "high" | "xhigh" | "max";
/** Claude mode: CLI path (null = found on PATH) and models (aliases like "sonnet" / "opus" or full ids). */
export interface ClaudeCode { exe?: string | null; model: string; vision_model: string; effort?: Effort | null }
export interface ClaudeStatus { found: boolean; logged_in: boolean; method?: string | null; version?: string | null; error?: string | null }
/** POST /api/settings/claude/test: CLI status + per model null (answered) or the error. */
export interface ClaudeTest extends ClaudeStatus { models: Record<string, string | null> }
export type Role = "script" | "vision" | "image" | "tts" | "voice" | "music";
export const ROLES: { key: Role; label: string; hint: string }[] = [
  { key: "script", label: "Scripts + tags", hint: "chat model" },
  { key: "vision", label: "Keyframe check", hint: "vision chat model (e.g. Qwen2.5-VL)" },
  { key: "image", label: "Images", hint: "image model with reference editing (e.g. Qwen-Image-Edit, FLUX.2)" },
  { key: "tts", label: "Voices", hint: "TTS; a cloning model (Higgs TTS 3, Qwen3-TTS Base) speaks in each character's designed voice" },
  { key: "voice", label: "Voice design (optional)", hint: "Qwen3-TTS VoiceDesign: makes each character's voice sample once" },
  { key: "music", label: "Music score (optional)", hint: "ACE-Step 1.5 API server: one instrumental score per episode (unless you upload music)" },
];
export interface RoleRef { server: string; model: string }
export interface Voices { female: string[]; male: string[]; narrator?: string | null }
/** image_model: SDXL + IPAdapter, or Qwen-Image-Edit-2511 with the sheets as "Picture n" references.
 *  video_sets: extra local video models kept installed (null = the ones on disk). */
export interface LocalEngines {
  ollama_exe: string; comfy_dir: string; comfy_python: string; comfy_url?: string; image_model: "sdxl" | "qwen_edit";
  video_sets?: string[] | null; voice_engine: "qwen3" | "kokoro"; music: boolean; foley: boolean;
}
/** Startup check + installs (GET /api/setup, RuntimeStatus.setup). */
export interface SetupItem {
  id: string; group: string; label: string; kind: string; state: "pending" | "running" | "done" | "failed" | "skipped";
  done_bytes: number; total_bytes: number; error?: string | null;
}
export interface SetupStatus { state: "idle" | "installing" | "done" | "failed"; message: string; items: SetupItem[] }
export interface ModelGroup { key: string; label: string; kind: "model" | "video" | "engine"; gb: number; hint: string; installed: boolean; needed: boolean; missing: string[] }

export interface Settings {
  mode: Mode; ask_on_start: boolean; lan_access: boolean;
  workspace?: string | null; workspace_active: string;   // projects folder (saved / in use now)
  roles: Partial<Record<Role, RoleRef>>; voices: Voices; local: LocalEngines; claude: ClaudeCode;
  servers: InferenceServer[];
  cloud_keys: Record<CloudProvider, { set: boolean; hint?: string | null; from_env: boolean }>;
  cloud_budget_usd: number;
  custom_video_models: CloudVideoModel[];
}
export type SettingsUpdate = Partial<Pick<Settings, "ask_on_start" | "lan_access" | "voices" | "local" | "claude"
  | "cloud_budget_usd" | "custom_video_models">> & {
  roles?: Partial<Record<Role, RoleRef | null>>; workspace?: string;
  fal_api_key?: string; replicate_api_token?: string; servers?: ServerUpdate[];
};
export interface Health {
  mode?: Mode; started?: boolean; ollama: boolean; comfyui: boolean;
  servers?: Record<string, boolean>;   // inference server id -> answers /models
  claude?: boolean;                    // Claude mode: the CLI is logged in
}
export interface EngineStatus { name: string; state: "stopped" | "starting" | "running" | "external" | "failed"; pid?: number | null; error?: string | null }
/** GET /api/runtime: the chosen mode, local engines and what still blocks it. */
export interface RuntimeStatus {
  mode: Mode; started: boolean; ask_on_start: boolean; engines: EngineStatus[];
  servers: Record<string, boolean>; issues: string[];
  claude?: ClaudeStatus | null;        // Claude mode only
  setup?: SetupStatus;                 // installs started after the mode was chosen
}
/** GET /api/home: the data folder (settings, logs, projects, engines); a new one applies on restart. */
export interface HomeInfo {
  home: string; default: string; chosen?: string | null; from_env: boolean; first_run: boolean; restart_needed: boolean;
}
/** POST /api/import: what was imported (a taken id gets a new one: renamed_from is the id in the zip). */
export interface ImportResult { kind: "series" | "project"; id: string; title: string; renamed_from?: string | null; files: number }
export interface ServerTest { ok: boolean; models: { id: string; chat: boolean; url: string }[]; voices: string[]; errors?: string[]; settings: Settings }

// ---------- analytics ----------

export interface MetricRecord {
  ts: string; type: "job" | "step"; job_id?: string | null; project_id?: string | null;
  // job
  kind?: string; status?: JobStatus; queued_s?: number; run_s?: number; error?: string | null;
  // step
  stage?: string; model?: string; seconds?: number; item?: string | null; ok?: boolean;
  [extra: string]: unknown;
}
export interface StageStat { stage: string; count: number; seconds: number; avg_s: number }
export interface ModelStat { model: string; stage: string; count: number; seconds: number; avg_s: number }
export interface DailyStat { date: string; jobs: number; errors: number; run_s: number }
export interface ProjectStat {
  project_id: string; series_id?: string | null; episode_number?: number | null; title: string;
  run_s: number; steps: number; jobs: number; models: string[]; last_ts?: string | null;
}
export interface AnalyticsSummary {
  totals: { jobs: number; done: number; error: number; cancelled: number; run_s: number; steps: number };
  by_stage: StageStat[]; by_model: ModelStat[]; daily: DailyStat[]; projects: ProjectStat[];
  qc: { score: number; count: number }[];
  recent_jobs: MetricRecord[]; errors: MetricRecord[];
}
export interface ModelsInfo {
  script: { provider: string; model: string }; vision: string;
  image: { style: string; checkpoint: string }[];
  video: { key: string; label: string; fps: number; max_s: number }[];
  tts: { engine: string; voices: string[] };
}
export interface InventoryRow {
  project_id: string; series_id?: string | null; episode_number?: number | null; title: string;
  video_mode: VideoMode; shots: number; keyframes: number; clips_by_model: Record<string, number>;
  voices: number; outputs: number; qc_avg?: number | null; duration_s: number; disk_bytes: number;
}
export interface SystemStatus {
  comfyui: { ok: boolean; device?: string; vram_total?: number; vram_free?: number; ram_total?: number; ram_free?: number };
  ollama: { ok: boolean; loaded: { name: string; size_vram: number }[] };
  disk: { projects_bytes: number; free_bytes: number };
  queue: { running?: Job | null; queued: number };
}
export interface LogFile { name: string; size: number; modified: string }

// ---------- editor ----------

export type Transition = "cut" | "fade" | "crossfade" | "white_flash" | "slide_left" | "slide_up" | "zoom";
export type FilterPreset = "none" | "bw" | "warm" | "cool" | "vintage" | "dramatic" | "vivid" | "faded";
export type TextStyle = "caption" | "title" | "name" | "big";
export type TextPosition = "top" | "middle" | "bottom" | "lower_third";
export interface EditClip {
  id: string; label: string; src_in: number; src_out: number; speed: number; filter: FilterPreset;
  transition: Transition; transition_s: number; freeze_s: number; mute: boolean;
}
export interface EditText { id: string; text: string; start: number; end: number; style: TextStyle; position: TextPosition }
export interface Edit {
  source: string; clips: EditClip[]; texts: EditText[]; captions: boolean; output?: string | null; updated_at?: string;
}
export interface EditView {
  edit: Edit; saved: boolean; source_duration: number; length: number; captions: [number, number, string][];
  source_captions: [number, number, string][];
}

// ---------- publish / cleanup ----------

export type CheckStatus = "ok" | "warn" | "fail";
export interface Check { key: string; label: string; status: CheckStatus; detail?: string | null }
export interface MediaFile { path: string; size: number; modified: string; duration_s?: number | null }
export interface PublishEpisode {
  project: Project; checks: Check[]; outputs: MediaFile[]; finals: MediaFile[];
  thumbnails: string[];   // candidate thumbnail paths relative to the project folder (keyframes etc.)
}
export interface PublishSeries { series: SeriesDetail; episodes: PublishEpisode[]; packages: MediaFile[] }
export type CleanupKind = "project" | "series";
export interface CleanupFile { path: string; size: number; referenced: boolean }
export interface CleanupGroup { category: string; files: CleanupFile[]; bytes: number; unused_bytes: number }
export interface CleanupReport {
  groups: CleanupGroup[]; total_bytes: number; unused_bytes: number; trash_bytes: number;
  moved?: number;                          // POST cleanup: files moved to .trash
  restored?: number; conflicts?: number;   // restore: files moved back / skipped because the path exists again
}

// ---------- client ----------

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const r = await fetch(url, {
    method,
    headers: body instanceof FormData || body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body instanceof FormData ? body : body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail ?? msg; } catch { /* not json */ }
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return r.json();
}

const qs = (params: Record<string, string | number | undefined | null>) => {
  const p = Object.entries(params).filter(([, v]) => v != null && v !== "") as [string, string | number][];
  return p.length ? "?" + new URLSearchParams(p.map(([k, v]) => [k, String(v)])).toString() : "";
};

const upload = (file: File) => {
  const fd = new FormData();
  fd.append("file", file);
  return fd;
};

export const api = {
  health: () => req<Health>("GET", "/api/health"),
  settings_get: () => req<Settings>("GET", "/api/settings"),
  settings_put: (data: SettingsUpdate) => req<Settings>("PUT", "/api/settings", data),
  videoModels: () => req<VideoModeInfo[]>("GET", "/api/video-models"),
  testServer: (id: string) => req<ServerTest>("POST", `/api/settings/servers/${encodeURIComponent(id)}/test`),
  detectComfy: () => req<ComfyFound[]>("GET", "/api/comfy/detect"),
  serverNeeds: () => req<ServerNeed[]>("GET", "/api/servers/needs"),
  setup: () => req<{ status: SetupStatus; groups: ModelGroup[] }>("GET", "/api/setup"),
  install: (groups?: string[]) => req<SetupStatus>("POST", "/api/setup/install", { groups: groups ?? null }),
  home: () => req<HomeInfo>("GET", "/api/home"),
  setHome: (path: string) => req<HomeInfo>("PUT", "/api/home", { path }),
  testClaude: () => req<ClaudeTest>("POST", "/api/settings/claude/test"),
  runtime: () => req<RuntimeStatus>("GET", "/api/runtime"),
  runtimeStart: (mode: Mode, ask_on_start?: boolean) => req<RuntimeStatus>("POST", "/api/runtime/start", { mode, ask_on_start }),

  // standalone dramas + episodes (an episode is a Project with series_id)
  projects: () => req<Project[]>("GET", "/api/projects"),
  project: (id: string) => req<Project>("GET", `/api/projects/${id}`),
  create: (data: ProjectCreate) => req<Project>("POST", "/api/projects", data),
  settings: (id: string, data: Partial<Pick<Project, "style" | "video_mode" | "target_seconds" | "brief">>) =>
    req<Project>("PATCH", `/api/projects/${id}`, data),
  saveStory: (id: string, story: Story) => req<Project>("PUT", `/api/projects/${id}/story`, story),
  run: (id: string, stage: Stage, opts: { shot_ids?: string[]; char_ids?: string[]; qc?: boolean } = {}) =>
    req<Job>("POST", `/api/projects/${id}/run/${stage}`, opts),
  /** Export (download link) and import of a series / standalone drama as a .zip, to move it to another PC. */
  exportUrl: (kind: "series" | "project", id: string) => `/api/${kind === "series" ? "series" : "projects"}/${encodeURIComponent(id)}/export`,
  importItem: (file: File) => req<ImportResult>("POST", "/api/import", upload(file)),
  uploadMusic: (id: string, file: File) => req<Project>("POST", `/api/projects/${id}/music`, upload(file)),
  removeMusic: (id: string) => req<Project>("DELETE", `/api/projects/${id}/music`),
  syncCharacters: (id: string) => req<Project>("POST", `/api/projects/${id}/sync-characters`),
  /** Copy a standalone drama into a new series as EP 1 (original untouched); optionally queue `extend`. */
  convertToSeries: (id: string, opts: { plan_more?: number } = {}) =>
    req<SeriesDetail>("POST", `/api/projects/${id}/convert-to-series`, opts),

  // series
  seriesList: () => req<SeriesDetail[]>("GET", "/api/series"),
  series: (sid: string) => req<SeriesDetail>("GET", `/api/series/${sid}`),
  createSeries: (data: SeriesCreate) => req<Series>("POST", "/api/series", data),
  updateSeries: (sid: string, data: SeriesUpdate) => req<SeriesDetail>("PUT", `/api/series/${sid}`, data),
  runSeries: (sid: string, stage: SeriesStage, opts: SeriesRunRequest = {}) =>
    req<Job>("POST", `/api/series/${sid}/run/${stage}`, opts),
  /** Ads: add a product photo or the logo / take one out of the brief (the file stays on disk). */
  uploadBriefFile: (kind: "series" | "project", id: string, what: "photo" | "logo", file: File) =>
    kind === "series" ? req<SeriesDetail>("POST", `/api/series/${id}/brief/${what}`, upload(file))
      : req<Project>("POST", `/api/projects/${id}/brief/${what}`, upload(file)),
  removeBriefFile: (kind: "series" | "project", id: string, path: string) =>
    kind === "series" ? req<SeriesDetail>("DELETE", `/api/series/${id}/brief${qs({ path })}`)
      : req<Project>("DELETE", `/api/projects/${id}/brief${qs({ path })}`),
  uploadCover: (sid: string, file: File) => req<SeriesDetail>("POST", `/api/series/${sid}/cover`, upload(file)),
  covers: (sid: string) => req<string[]>("GET", `/api/series/${sid}/covers`),
  createEpisode: (sid: string, data: EpisodeCreate = {}) => req<Project>("POST", `/api/series/${sid}/episodes`, data),

  // jobs
  jobs: (projectId?: string) => req<Job[]>("GET", `/api/jobs${qs({ project_id: projectId })}`),
  cancel: (jobId: string) => req<Job>("POST", `/api/jobs/${jobId}/cancel`),

  // analytics
  analytics: (f: { series_id?: string; project_id?: string; days?: number } = {}) =>
    req<AnalyticsSummary>("GET", `/api/analytics/summary${qs(f)}`),
  events: (f: { limit?: number; type?: "job" | "step"; project_id?: string } = {}) =>
    req<MetricRecord[]>("GET", `/api/analytics/events${qs(f)}`),
  models: () => req<ModelsInfo>("GET", "/api/analytics/models"),
  inventory: () => req<InventoryRow[]>("GET", "/api/analytics/inventory"),
  system: () => req<SystemStatus>("GET", "/api/system"),
  logs: () => req<LogFile[]>("GET", "/api/logs"),
  log: (name: string, f: { lines?: number; q?: string } = {}) =>
    req<{ name: string; lines: string[] }>("GET", `/api/logs/${encodeURIComponent(name)}${qs(f)}`),

  // publish
  publishSeries: (sid: string) => req<PublishSeries>("GET", `/api/publish/series/${sid}`),
  publishProject: (pid: string) => req<PublishEpisode>("GET", `/api/publish/projects/${pid}`),
  savePublish: (pid: string, meta: PublishMeta) => req<Project>("PUT", `/api/projects/${pid}/publish`, meta),
  renderPublish: (pid: string) => req<Job>("POST", `/api/projects/${pid}/publish/render`),
  getEdit: (pid: string) => req<EditView>("GET", `/api/projects/${pid}/edit`),
  saveEdit: (pid: string, edit: Edit) => req<EditView>("PUT", `/api/projects/${pid}/edit`, edit),
  resetEdit: (pid: string) => req<EditView>("DELETE", `/api/projects/${pid}/edit`),
  renderEdit: (pid: string) => req<Job>("POST", `/api/projects/${pid}/edit/render`),
  buildPackage: (sid: string) => req<Job>("POST", `/api/publish/series/${sid}/package`),
  srtUrl: (pid: string) => `/api/projects/${pid}/subtitles.srt`,

  // cleanup (generated files only; moves to .trash first, emptying trash is permanent)
  cleanupReport: (kind: CleanupKind, id: string) => req<CleanupReport>("GET", `/api/cleanup/${kind}/${id}`),
  cleanup: (kind: CleanupKind, id: string, body: { categories?: string[]; paths?: string[] }) =>
    req<CleanupReport>("POST", `/api/cleanup/${kind}/${id}`, body),
  restoreTrash: (kind: CleanupKind, id: string) => req<CleanupReport>("POST", `/api/cleanup/${kind}/${id}/trash/restore`),
  emptyTrash: (kind: CleanupKind, id: string) => req<CleanupReport>("DELETE", `/api/cleanup/${kind}/${id}/trash`),
};

// ---------- files ----------

const EPISODE_ID = /^([a-z0-9]{10})-ep(\d{2,3})$/;

/** Folder of a project relative to /files (mirrors storage.project_dir). */
export function projectDir(projectId: string): string {
  const m = EPISODE_ID.exec(projectId);
  return m ? `${m[1]}/episodes/ep${String(+m[2]).padStart(2, "0")}` : projectId;
}

/** URL of a file stored in a project (standalone drama or episode). */
export const fileUrl = (projectId: string, rel?: string | null) =>
  rel ? `/files/${projectDir(projectId)}/${rel}` : undefined;

/** URL of a file stored in a series folder (cover, series portraits, packages). */
export const seriesFileUrl = (seriesId: string, rel?: string | null) =>
  rel ? `/files/${seriesId}/${rel}` : undefined;

export const seriesOfProject = (projectId: string) => EPISODE_ID.exec(projectId)?.[1] ?? null;

export const fmtBytes = (n: number) =>
  n < 1024 ? `${n} B` : n < 1024 ** 2 ? `${(n / 1024).toFixed(0)} KB` : n < 1024 ** 3 ? `${(n / 1024 ** 2).toFixed(1)} MB` : `${(n / 1024 ** 3).toFixed(2)} GB`;

export const fmtSeconds = (s: number) =>
  s < 60 ? `${s.toFixed(0)}s` : s < 3600 ? `${Math.floor(s / 60)}m ${Math.round(s % 60)}s` : `${Math.floor(s / 3600)}h ${Math.round((s % 3600) / 60)}m`;
