"""Local reference models: Qwen-Image-Edit-2511 (images from "Picture n" references) and Wan 2.1 VACE 14B
(video from the keyframe + character sheets), both in ComfyUI."""
import pytest

from app import comfy_client, config, server_media, settings_store, workflows
from app.pipeline import motion, visuals
from app.settings_store import SettingsUpdate
from tests.test_scene_clips import project_with_media
from tests.test_series import FakeComfy


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(settings_store, "SETTINGS_PATH", tmp_path / "settings.json")


def classes(wf: dict) -> list[str]:
    return [n["class_type"] for n in wf.values()]


def node(wf: dict, cls: str) -> dict:
    return next(n["inputs"] for n in wf.values() if n["class_type"] == cls)


def use_qwen(mode="claude") -> settings_store.Settings:
    s = settings_store.load()
    return settings_store.update(SettingsUpdate(mode=mode, local=s.local.model_copy(update={"image_model": "qwen_edit"})))


def test_qwen_edit_graph_wires_up_to_three_pictures():
    wf = workflows.qwen_edit("Picture 1 smiles", "blurry", 7, "p", ["a.png", "b.png", "c.png", "d.png"], 768, 1344)
    enc = [n["inputs"] for n in wf.values() if n["class_type"] == "TextEncodeQwenImageEditPlus"]
    assert len(enc) == 2 and {k for k in enc[0] if k.startswith("image")} == {"image1", "image2", "image3"}
    assert classes(wf).count("LoadImage") == 3
    assert node(wf, "CLIPLoaderGGUF") == {"clip_name": workflows.QWEN_EDIT_CLIP, "type": "qwen_image"}
    assert node(wf, "KSampler")["steps"] == 4 and node(wf, "KSampler")["cfg"] == 1.0
    assert node(wf, "EmptySD3LatentImage")["height"] == 1344
    assert "LoadImage" not in classes(workflows.qwen_edit("a street", "", 1, "p", [], 768, 1344))


def test_image_model_setting_decides_the_reference_path():
    s = settings_store.load()
    assert not settings_store.ref_images(s)
    s = use_qwen("local")
    assert settings_store.ref_images(s) and server_media.max_refs(s) == 3
    assert server_media.image_model(s) == f"comfyui:{workflows.QWEN_EDIT_UNET}"
    assert settings_store.ref_images(settings_store.update(SettingsUpdate(mode="server")))


async def test_local_image_request_runs_qwen_in_comfyui(monkeypatch, tmp_path):
    fake = FakeComfy()
    monkeypatch.setattr(comfy_client, "Comfy", lambda: fake)
    refs = []
    for i in range(4):
        p = tmp_path / f"r{i}.png"
        p.write_bytes(b"png")
        refs.append(p)
    dest = await server_media.image("Picture 1 in Picture 2", tmp_path / "out" / "k_5.png", refs=refs,
                                    size="1024x1024", seed=5, s=use_qwen())
    assert dest.is_file() and len(fake.uploads) == 3
    wf = fake.workflows[0]
    assert node(wf, "EmptySD3LatentImage")["width"] == 1024 and node(wf, "KSampler")["seed"] == 5


async def test_keyframes_with_qwen_skip_the_plate_when_three_people(monkeypatch):
    use_qwen()
    p = project_with_media("wan5b", shots=1)
    scene, shot = p.story.scenes[0], p.story.scenes[0].shots[0]
    calls = []

    async def image(prompt, dest, *, refs=None, **kw):
        calls.append((prompt, refs))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"png")
        return dest
    monkeypatch.setattr(server_media, "image", image)
    monkeypatch.setattr(visuals, "is_collage", lambda path: None)
    chars = {c.id: c for c in p.story.characters}
    await visuals._render_keyframe(p, shot, scene, chars, None, {})
    prompt, refs = calls[0]
    assert "Picture 1" in prompt and len(refs) == len([c for c in shot.characters if c in chars][:3])


def test_vace_graph_pins_the_keyframe_and_uses_stitched_refs():
    wf = workflows.wan_vace("kf.png", "walks", "static", 3, 81, "p", refs=["a.png", "b.png"])
    vace = node(wf, "WanVaceToVideo")
    assert vace["length"] == 81 and "reference_image" in vace and "control_masks" in vace
    assert classes(wf).count("ImageStitch") == 1 and "TrimVideoLatent" in classes(wf)
    assert node(wf, "UnetLoaderGGUF")["unet_name"] == workflows.WAN_VACE_UNET
    assert "reference_image" not in node(workflows.wan_vace("kf.png", "w", "", 3, 81, "p"), "WanVaceToVideo")


async def test_vace_clip_uploads_the_shot_people_sheets():
    settings_store.update(SettingsUpdate(mode="claude"))
    assert motion.video_modes()["vace"].available
    p = project_with_media("vace", shots=1)
    shot = p.story.scenes[0].shots[0]
    fake = FakeComfy()
    await motion.render_clip(p, shot, "vace", fake, "clips/x.mp4")
    people = [c for c in shot.characters if c in {x.id for x in p.story.characters}][:3]
    assert len(fake.uploads) == 1 + len(people)
    assert motion.clip_frames(4.0, "vace") == 65
