"""Prompt building, timing and a real ffmpeg assembly (Ken Burns mode, synthetic media)."""
import pytest

from app import config, storage, workflows
from app.pipeline import assemble, motion, script, visuals
from app.schemas import OutlineDraft, ProjectCreate, ShotListDraft
from tests.test_script import OUTLINE, shotlist


@pytest.fixture(autouse=True)
def tmp_projects(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path)


def story(n=4):
    return script.build_story(OutlineDraft.model_validate(OUTLINE), ShotListDraft.model_validate(shotlist(n)))


def test_clip_frames_are_4k_plus_1_and_capped():
    for d in (2.0, 2.7, 3.0, 5.5):
        f = motion.clip_frames(d)
        assert (f - 1) % 4 == 0
        assert f <= config.CLIP_MAX_S * config.CLIP_FPS + 4


def test_frame_rules_per_video_model():
    assert (motion.clip_frames(5.0, "wan14b") - 1) % 4 == 0 and motion.clip_frames(5.0, "wan14b") == 81
    f = motion.clip_frames(4.0, "ltx23")
    assert (f - 1) % 8 == 0 and f == 97


def test_video_workflows_build():
    w = workflows.wan14b_i2v("k.png", "p", "n", 1, 49, "x")
    ks = [n for n in w.values() if n["class_type"] == "KSamplerAdvanced"]
    assert [k["inputs"]["end_at_step"] for k in ks] == [2, 10000]
    lt = workflows.ltx23_i2v("k.png", "p", "n", 1, 97, "x")
    classes = {n["class_type"] for n in lt.values()}
    assert {"LTXVConcatAVLatent", "LTXVAudioVAEDecode", "DualCLIPLoaderGGUF"} <= classes
    silent = workflows.ltx23_i2v("k.png", "p", "n", 1, 97, "x", audio=False)
    assert "LTXVAudioVAEDecode" not in {n["class_type"] for n in silent.values()}


def _classes(wf):
    return [n["class_type"] for n in wf.values()]


def test_ltx_upscale_two_stage():
    wf = workflows.ltx23_i2v("k.png", "p", "n", 7, 97, "x", width=576, height=1024)
    c = _classes(wf)
    assert {"LTXVLatentUpsampler", "LatentUpscaleModelLoader", "LTXVCropGuides"} <= set(c)
    assert c.count("SamplerCustomAdvanced") == 2
    empty = next(n["inputs"] for n in wf.values() if n["class_type"] == "EmptyLTXVLatentVideo")
    assert (empty["width"], empty["height"]) == (288, 512)
    seeds = [n["inputs"]["noise_seed"] for n in wf.values() if n["class_type"] == "RandomNoise"]
    assert seeds == [7, 8]
    sizes = [n["inputs"][k] for n in wf.values() for k in ("width", "height") if k in n["inputs"]]
    assert sizes and all(v % 32 == 0 for v in sizes)
    scales = {(n["inputs"]["width"], n["inputs"]["height"]) for n in wf.values() if n["class_type"] == "ImageScale"}
    assert scales == {(288, 512), (576, 1024)}


def test_ltx_upscale_silent_and_single_stage():
    silent = _classes(workflows.ltx23_i2v("k.png", "p", "n", 1, 97, "x", audio=False))
    assert not {"LTXVEmptyLatentAudio", "LTXVConcatAVLatent", "LTXVSeparateAVLatent",
                "LTXVAudioVAEDecode"} & set(silent)
    assert silent.count("SamplerCustomAdvanced") == 2
    single = _classes(workflows.ltx23_i2v("k.png", "p", "n", 1, 97, "x", upscale=False))
    assert single.count("SamplerCustomAdvanced") == 1 and "LTXVLatentUpsampler" not in single


def test_ltx_registry_uses_upscale_defaults():
    wf = motion.VIDEO_MODELS["ltx23"].build("k.png", "p", motion.NEGATIVE, 1, 97, "x")
    empty = next(n["inputs"] for n in wf.values() if n["class_type"] == "EmptyLTXVLatentVideo")
    assert (empty["width"], empty["height"]) == (config.LTX_W // 2, config.LTX_H // 2)


def test_ltx_unet_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "COMFY_MODELS_DIR", tmp_path)
    assert workflows.ltx_unet() == workflows.LTX_UNET_FALLBACK
    (tmp_path / "unet").mkdir()
    (tmp_path / "unet" / workflows.LTX_UNET).write_bytes(b"x")
    assert workflows.ltx_unet() == workflows.LTX_UNET


def test_old_wan_mode_is_aliased():
    from app.schemas import ProjectCreate
    assert ProjectCreate(premise="x", video_mode="wan").video_mode == "wan5b"


def test_shot_prompt_replaces_names_and_places_people():
    s = story()
    shot = s.scenes[0].shots[0]
    shot.characters = ["c1", "c2"]
    shot.visual = "Mia glares at Leo's hand while c2 looks away"
    p = visuals.shot_prompt(shot, s.scenes[0], {c.id: c for c in s.characters}, "realistic")
    assert "Mia" not in p and "Leo" not in p
    assert "the young woman glares at the young man's hand while the young man looks away" in p
    assert "on the left" in p and "on the right" in p


def test_anime_prompt_has_count_tags():
    s = story()
    shot = s.scenes[0].shots[0]
    shot.characters = ["c1", "c2"]
    p = visuals.shot_prompt(shot, s.scenes[0], {c.id: c for c in s.characters}, "anime")
    assert p.startswith("1girl, 1boy")


def test_keyframe_workflow_masks_per_character():
    wf = workflows.keyframe("realistic", "x", 1, "p", ["a.png", "b.png"])
    classes = [n["class_type"] for n in wf.values()]
    assert classes.count("IPAdapterAdvanced") == 2 and classes.count("MaskComposite") == 2
    solo = workflows.keyframe("anime", "x", 1, "p", ["a.png"], ref_start=0.3)
    assert "MaskComposite" not in [n["class_type"] for n in solo.values()]
    ipa = next(n for n in solo.values() if n["class_type"] == "IPAdapterAdvanced")
    assert ipa["inputs"]["start_at"] == 0.3
    neg = next(n for n in solo.values() if n["class_type"] == "CLIPTextEncode" and "lowres" in n["inputs"]["text"])
    assert "multiple panels" in neg["inputs"]["text"]


def test_collage_detector(tmp_path):
    """Two different pictures stacked = collage; one smooth picture with a hard floor edge near the bottom = fine."""
    ff = assemble.find_tool("ffmpeg")
    stacked, single = tmp_path / "stacked.png", tmp_path / "single.png"
    assemble.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=768x640", "-f", "lavfi",
                  "-i", "mandelbrot=s=768x704", "-filter_complex", "[0][1]vstack", "-frames:v", "1", stacked])
    assemble.run([ff, "-v", "error", "-f", "lavfi", "-i", "gradients=s=768x1344:seed=3", "-vf",
                  "drawbox=y=1220:w=768:h=124:c=black:t=fill", "-frames:v", "1", single])
    assert visuals.is_collage(stacked)
    assert visuals.is_collage(single) is None


def test_timeline_and_ass():
    s = story(2)
    shots = [sh for sc in s.scenes for sh in sc.shots]
    for sh in shots:
        sh.dialogue[0].audio, sh.dialogue[0].audio_s = "a.wav", 1.0
    ev = assemble.build_timeline(shots)
    assert ev[0][0] == pytest.approx(0.25)
    assert ev[1][0] == pytest.approx(shots[0].duration_s + 0.25)
    assert assemble.ass_time(3723.456) == "1:02:03.46"


def test_assemble_kenburns_end_to_end():
    try:
        ff = assemble.find_tool("ffmpeg")
    except FileNotFoundError:
        pytest.skip("ffmpeg not installed")
    project = storage.create(ProjectCreate(premise="x", target_seconds=15, video_mode="kenburns"))
    project.story = story(2)
    pdir = storage.project_dir(project.id)
    (pdir / "keyframes").mkdir(parents=True)
    (pdir / "audio").mkdir()
    assemble.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=768x1344", "-frames:v", "1",
                  pdir / "keyframes" / "k.png"])
    assemble.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=1", pdir / "audio" / "a.wav"])
    for sh in [sh for sc in project.story.scenes for sh in sc.shots]:
        sh.keyframe, sh.duration_s = "keyframes/k.png", 2.0
        sh.dialogue[0].audio, sh.dialogue[0].audio_s = "audio/a.wav", 1.0
    storage.save(project)
    rel = assemble._assemble_sync(project, lambda *_: None)
    out = pdir / rel
    assert out.exists()
    assert assemble.media_duration(out) == pytest.approx(4.0, abs=0.15)
