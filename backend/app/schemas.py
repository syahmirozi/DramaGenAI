"""Data model for a drama project.

`*Draft` models are what the LLM fills in (kept small so a 14B model follows them);
the stored models add ids, voices and computed fields.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field, field_validator

Style = Literal["realistic", "anime"]
# what is made: a short drama, an ad / promotion video, a documentary, or a narrated story (e.g. horror)
Format = Literal["drama", "ad", "documentary", "story"]
Gender = Literal["female", "male"]
ShotType = Literal["extreme close-up", "close-up", "medium shot", "medium close-up",
                   "wide shot", "over-the-shoulder", "two-shot", "insert"]


# ---------- LLM drafts ----------

class CharacterDraft(BaseModel):
    id: str = Field(description="short id like c1, c2")
    name: str
    gender: Gender
    age: int
    role: str = Field(description="e.g. heroine, love interest, villain, rival")
    personality: str
    appearance: str = Field(description="visual description for an image model: face, hair, body, skin, distinctive features; no clothing")
    wardrobe: str = Field(description="default outfit, visual terms")
    voice_style: str = Field("", description="how they sound, for a voice actor: pitch, pace, texture, accent, "
                                             "e.g. 'low, slow, husky baritone with a faint British accent'")


class OutlineDraft(BaseModel):
    title: str
    logline: str
    synopsis: str
    hook: str = Field(description="what grabs the viewer in the first 3 seconds")
    twist: str
    cliffhanger: str
    beats: list[str] = Field(description="6-10 story beats in order, one sentence each, from hook to cliffhanger")
    characters: list[CharacterDraft]


class LineDraft(BaseModel):
    character_id: str = Field(description="id of the speaking character, or 'narrator'")
    text: str
    emotion: str


class ShotDraft(BaseModel):
    shot_type: ShotType
    characters: list[str] = Field(description="ids of characters visible in the shot")
    visual: str = Field(description="one still frame, 15-40 words: who (by name), pose, facial expression, setting details, lighting")
    motion: str = Field(description="one sentence: the subject's physical action AND a camera move (push-in, pan, handheld, tilt, pull-back). Never just 'static'")
    dialogue: list[LineDraft] = Field(default_factory=list, description="0-2 short lines spoken in this shot")
    product: bool = Field(False, description="ads only: the advertised product is visible in this shot")


class SceneDraft(BaseModel):
    location: str
    time_of_day: str
    mood: str
    shots: list[ShotDraft]


class ShotListDraft(BaseModel):
    scenes: list[SceneDraft]


# ---------- Stored ----------

SheetView = Literal["face", "front", "back", "sheet"]  # sheet = the three side by side


class Look(BaseModel):
    """Outfit or age variant of a character (flashback outfit, infant, disguise …) with its own sheet.
    Scenes pick a look per character; the character's own wardrobe is the implicit "default" look."""
    id: str = Field(pattern=r"^[a-z0-9_]{1,24}$")
    name: str
    wardrobe: str
    appearance: Optional[str] = None     # replaces the character's appearance (e.g. a younger age)
    body_tags: str = ""                  # image-model tags; empty = the character's
    outfit_tags: str = ""
    sheet: dict[str, str] = Field(default_factory=dict)   # SheetView -> path
    sheet_seed: Optional[int] = None


class Character(CharacterDraft):
    voice: str
    portrait: Optional[str] = None      # path relative to the project (or series) folder; = sheet["face"] once sheets exist
    portrait_seed: Optional[int] = None
    introduced_in: Optional[int] = None  # series: episode that added this character (None = series bible)
    body_tags: str = ""                 # short image-model tags (face, hair, body) — kept first in prompts
    outfit_tags: str = ""               # default outfit as tags
    sheet: dict[str, str] = Field(default_factory=dict)   # default look: SheetView -> path
    sheet_seed: Optional[int] = None
    looks: list[Look] = Field(default_factory=list)
    # voice sheet: a designed sample (Qwen3-TTS VoiceDesign) every line is cloned from
    voice_sample: Optional[str] = None  # path relative to the project (or series) folder
    voice_text: Optional[str] = None    # what the sample says (cloning needs the transcript)
    voice_seed: Optional[int] = None


class Location(BaseModel):
    """A place reused across scenes/episodes; the plate is an empty wide shot (people come from sheets)."""
    id: str
    name: str                            # matches Scene.location (case/space-insensitive)
    description: str = ""
    tags: str = ""
    plate: Optional[str] = None
    plate_seed: Optional[int] = None


class Line(LineDraft):
    audio: Optional[str] = None
    audio_s: Optional[float] = None


class Shot(BaseModel):
    id: str
    shot_type: ShotType
    characters: list[str]
    visual: str
    motion: str
    dialogue: list[Line]
    duration_s: float
    keyframe: Optional[str] = None
    keyframe_seed: Optional[int] = None
    qc_score: Optional[int] = None
    qc_notes: Optional[str] = None
    clip: Optional[str] = None
    clip_seed: Optional[int] = None
    clip_model: Optional[str] = None   # video_mode that rendered `clip`
    clip_offset_s: Optional[float] = None  # scene clips: where this shot starts inside `clip`
    clip_audio: bool = False           # the clip carries this shot's dialogue (model-spoken, lip-synced)
    sfx: Optional[str] = None          # Foley for this shot's clip (sound.py), mixed under the dialogue
    product: bool = False              # ads: the product is in frame (its photo becomes a reference)


class Scene(BaseModel):
    id: str
    location: str
    time_of_day: str
    mood: str
    shots: list[Shot]
    location_id: Optional[str] = None                     # set when the location is matched/created
    looks: dict[str, str] = Field(default_factory=dict)   # character id -> Look.id ("default" if absent)


class Story(BaseModel):
    title: str
    logline: str
    synopsis: str
    hook: str
    twist: str
    cliffhanger: str
    beats: list[str] = Field(default_factory=list)
    characters: list[Character]
    scenes: list[Scene] = Field(default_factory=list)

    @property
    def duration_s(self) -> float:
        return round(sum(s.duration_s for sc in self.scenes for s in sc.shots), 1)


# "kenburns", a local ComfyUI model (wan5b, wan14b, ltx23) or a cloud model key (fal_seedance2, custom …).
# Stored projects accept any key; requests are checked against pipeline.motion.video_modes().
VideoMode = Annotated[str, Field(pattern=r"^[a-z0-9_]{2,40}$")]
VIDEO_MODE_ALIASES = {"wan": "wan5b"}  # older projects


def _video_mode(v, strict: bool = True):
    v = VIDEO_MODE_ALIASES.get(v, v)
    if strict and v is not None:
        from .pipeline.motion import video_modes  # late: motion imports this module
        if v not in video_modes():
            raise ValueError(f"unknown video mode {v!r}")
    return v


class CloudVideoModel(BaseModel):
    """An image-to-video endpoint: fal.ai, Replicate, or a model on the user's own inference server
    (vLLM-Omni /v1/videos). Built-ins live in cloud_video.CATALOG; server models come from Settings
    (cloud_video.server_models); more can be added in Settings without code."""
    key: str = Field(pattern=r"^[a-z0-9_]{2,40}$")
    label: str
    provider: Literal["fal", "replicate", "server"]
    endpoint: str = Field(description="fal model id (fal-ai/kling-video/…), Replicate owner/name, or the server's model id")
    servers: list[str] = Field(default_factory=list,
                               description="provider 'server': inference server ids; several = clips render in parallel")
    image_field: str = "image_url"
    durations: list[int] = Field(min_length=1, description="clip lengths (s) the API accepts")
    duration_field: Optional[str] = "duration"
    duration_fmt: str = Field("{s}", description='"{s}" -> "5", "{s}s" -> "5s", "int" -> 5')
    negative_field: Optional[str] = None
    seed_field: Optional[str] = None
    extra: dict = Field(default_factory=dict, description="fixed inputs, e.g. resolution, aspect_ratio")
    usd_per_s: float = Field(0.0, ge=0, description="price estimate per second of video")
    audio: bool = False
    hint: str = ""
    prompt_prefix: str = Field("", description="put before every per-shot prompt, e.g. how to use the reference image")
    # scene mode: one multi-shot clip per scene (or per <=max_scene_s chunk of it) with character sheets
    # as references and the dialogue spoken by the model (lip-synced); see pipeline/scene_clips.py
    scene_adapter: Optional[Literal["kling3", "seedance2_ref", "h3_ref"]] = None
    max_scene_s: int = Field(15, ge=3, le=60)


class AdBrief(BaseModel):
    """Ads / promotion videos: what is advertised. Photos and logo are uploaded files (relative to the series
    folder, or the project folder for a standalone video); the first photo is the product reference."""
    product: str = ""
    brand: str = ""
    description: str = Field("", description="what the product is and looks like")
    selling_points: str = ""
    audience: str = ""
    cta: str = Field("", description="call to action on the end card, e.g. 'Order now at shop.com'")
    photos: list[str] = Field(default_factory=list)
    logo: Optional[str] = None


class ProjectCreate(BaseModel):
    premise: str
    format: Format = "drama"
    brief: Optional[AdBrief] = None     # ads
    genre: str = "romance"
    style: Style = "realistic"
    target_seconds: int = Field(60, ge=15, le=180)
    video_mode: VideoMode = Field("wan5b", description="kenburns = pan/zoom on keyframes; others = AI video model")

    @field_validator("video_mode", mode="before")
    @classmethod
    def _alias(cls, v):
        return _video_mode(v)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PublishMeta(BaseModel):
    """Publish page: metadata and light edits applied when rendering the publish version."""
    title: str = ""
    caption: str = ""
    hashtags: list[str] = Field(default_factory=list)
    source: Optional[str] = None      # output/*.mp4 to publish from (None = project.output)
    trim_start: float = Field(0.0, ge=0)
    trim_end: float = Field(0.0, ge=0)  # seconds cut from the end
    intro_card: bool = True           # series title + "EP n" card at the start
    outro_card: bool = True
    outro_text: str = "To be continued…"
    thumbnail: Optional[str] = None   # relative path (a keyframe, the cover, or a rendered thumb)
    final: Optional[str] = None       # publish/<timestamp>.mp4, the rendered publish version
    ready: bool = False               # user marked the episode ready to post


# ---------- Editor (Publish page) ----------

Transition = Literal["cut", "fade", "crossfade", "white_flash", "slide_left", "slide_up", "zoom"]
FilterPreset = Literal["none", "bw", "warm", "cool", "vintage", "dramatic", "vivid", "faded"]
TextStyle = Literal["caption", "title", "name", "big"]
TextPosition = Literal["top", "middle", "bottom", "lower_third"]


class EditClip(BaseModel):
    """A piece of the source video placed on the timeline (in list order)."""
    id: str
    label: str = ""                      # e.g. the shot id it came from
    src_in: float = Field(ge=0)          # seconds in the source
    src_out: float = Field(gt=0)
    speed: float = Field(1.0, ge=0.25, le=4.0)   # <1 = slow motion
    filter: FilterPreset = "none"
    transition: Transition = "cut"       # into this clip from the previous one
    transition_s: float = Field(0.5, ge=0.1, le=2.0)
    freeze_s: float = Field(0.0, ge=0, le=5)     # hold the last frame (cliffhanger ending)
    mute: bool = False


class EditText(BaseModel):
    """Text on the edited timeline (title, a name the first time someone appears, a note …)."""
    id: str
    text: str
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    style: TextStyle = "caption"
    position: TextPosition = "bottom"


class Edit(BaseModel):
    source: str                          # output/<ts>.clean.mp4 (no burned subtitles) or another output
    clips: list[EditClip] = Field(min_length=1)
    texts: list[EditText] = Field(default_factory=list)
    captions: bool = True                # burn the dialogue subtitles, re-timed through cuts and speed
    output: Optional[str] = None         # last render: output/edit_<ts>.mp4
    updated_at: str = Field(default_factory=_now)


class Project(ProjectCreate):
    id: str
    created_at: str = Field(default_factory=_now)
    updated_at: str = Field(default_factory=_now)
    story: Optional[Story] = None
    music: Optional[str] = None     # optional background track, relative path
    output: Optional[str] = None    # final MP4, relative path
    series_id: Optional[str] = None       # set for episodes of a series (None = standalone drama)
    episode_number: Optional[int] = None
    publish: PublishMeta = Field(default_factory=PublishMeta)
    edit: Optional[Edit] = None

    @field_validator("video_mode", mode="before")
    @classmethod
    def _alias(cls, v):  # stored: keep keys of models removed since
        return _video_mode(v, strict=False)


class ProjectSettings(BaseModel):
    """Fields the user can change after creation."""
    style: Optional[Style] = None
    video_mode: Optional[VideoMode] = None
    target_seconds: Optional[int] = Field(None, ge=15, le=180)
    brief: Optional[AdBrief] = None     # standalone ads

    @field_validator("video_mode", mode="before")
    @classmethod
    def _alias(cls, v):
        return _video_mode(v)


# ---------- Series ----------
# A series folder holds the bible (title, synopsis, storyline, characters, cover);
# each episode is a normal Project stored under projects/<series_id>/episodes/epNN/.

class EpisodePlanDraft(BaseModel):
    number: int
    title: str
    synopsis: str = Field(description="3-4 sentences: what happens in this episode")
    cliffhanger: str = Field(description="the closing hook that makes viewers watch the next episode")


class SeriesOutlineDraft(BaseModel):
    title: str
    logline: str
    synopsis: str = Field(description="the whole series arc in 5-8 sentences")
    characters: list[CharacterDraft]
    storyline: list[EpisodePlanDraft] = Field(description="one entry per episode, in order")


class EpisodePlan(EpisodePlanDraft):
    pass


class SeriesCreate(BaseModel):
    premise: str
    format: Format = "drama"             # episodes inherit it
    brief: Optional[AdBrief] = None      # ads: shared by every episode
    genre: str = "romance"
    style: Style = "realistic"
    episode_count: int = Field(8, ge=1, le=60)
    episode_seconds: int = Field(60, ge=15, le=180)   # target length of each episode
    video_mode: VideoMode = "wan5b"                   # default for new episodes

    @field_validator("video_mode", mode="before")
    @classmethod
    def _alias(cls, v):
        return _video_mode(v)


class Series(SeriesCreate):
    id: str
    created_at: str = Field(default_factory=_now)
    updated_at: str = Field(default_factory=_now)
    title: Optional[str] = None          # None until the outline is written
    logline: str = ""
    synopsis: str = ""
    characters: list[Character] = Field(default_factory=list)   # portraits under <series>/characters/
    storyline: list[EpisodePlan] = Field(default_factory=list)  # the plan; episodes are created from it
    cover: Optional[str] = None          # covers/<seed>.png or covers/upload_<ts>.<ext>
    cover_seed: Optional[int] = None
    cover_prompt: Optional[str] = None
    locations: list[Location] = Field(default_factory=list)

    @field_validator("video_mode", mode="before")
    @classmethod
    def _alias(cls, v):  # stored: keep keys of models removed since
        return _video_mode(v, strict=False)


class SeriesUpdate(BaseModel):
    """Bible edits from the UI; omitted fields are unchanged."""
    title: Optional[str] = None
    logline: Optional[str] = None
    synopsis: Optional[str] = None
    genre: Optional[str] = None
    brief: Optional[AdBrief] = None
    style: Optional[Style] = None
    episode_count: Optional[int] = Field(None, ge=1, le=60)
    episode_seconds: Optional[int] = Field(None, ge=15, le=180)
    video_mode: Optional[VideoMode] = None
    characters: Optional[list[Character]] = None
    storyline: Optional[list[EpisodePlan]] = None
    cover: Optional[str] = None
    cover_prompt: Optional[str] = None
    locations: Optional[list[Location]] = None

    @field_validator("video_mode", mode="before")
    @classmethod
    def _alias(cls, v):
        return _video_mode(v)


class EpisodeCreate(BaseModel):
    number: Optional[int] = None         # default: first storyline entry without an episode yet
    video_mode: Optional[VideoMode] = None
    target_seconds: Optional[int] = Field(None, ge=15, le=180)

    @field_validator("video_mode", mode="before")
    @classmethod
    def _alias(cls, v):
        return _video_mode(v)


class EpisodeSummary(BaseModel):
    id: str
    number: int
    title: str                           # story title, else the storyline title
    video_mode: VideoMode
    has_script: bool
    shots: int = 0
    keyframes: int = 0
    clips: int = 0                       # clips matching the episode's video_mode
    voices: int = 0                      # shots whose lines all have audio
    duration_s: float = 0.0
    output: Optional[str] = None
    publish_final: Optional[str] = None
    ready: bool = False
    updated_at: str


class SeriesDetail(Series):
    episodes: list[EpisodeSummary] = Field(default_factory=list)
