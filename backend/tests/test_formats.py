"""Formats beyond the drama: ads (brief, product photos as references, end card), documentaries and narrated
stories (narration-led scripts), horror music; series + episodes carry the format."""
import io
import json

import pytest
from fastapi.testclient import TestClient

from app import config, server_media, settings_store, storage
from app.pipeline import assemble, formats, script, sound, visuals
from app.schemas import AdBrief, EpisodePlan, OutlineDraft, ProjectCreate, SeriesCreate, ShotListDraft
from tests.test_scene_clips import ff
from tests.test_script import OUTLINE, FakeLLM, shot

BRIEF = AdBrief(product="GlowCup", brand="Lumo", description="a matte white smart mug with a ring of blue light",
                selling_points="keeps coffee at 60°C for 3 hours", cta="Get yours at lumo.shop")


@pytest.fixture(autouse=True)
def tmp_projects(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path)

    async def no_free():
        pass
    monkeypatch.setattr(script, "free_comfy", no_free)


def narrated(n=8, speaker="narrator", visual="The GlowCup glows blue on a kitchen counter at dawn, steam rising, warm light"):
    shots = [shot([], [(speaker, "Every morning starts the same way, with a cup that has gone cold too soon.")],
                  visual=visual) for _ in range(n)]
    return {"scenes": [{"location": "kitchen", "time_of_day": "morning", "mood": "calm", "shots": shots}]}


def test_specs_and_drama_prompts_unchanged():
    assert formats.rules("drama") == "" and formats.system("drama").startswith("You are a head writer")
    for fmt in ("ad", "documentary", "story"):
        assert formats.rules(fmt).strip().startswith("FORMAT:") and "JSON" in formats.system(fmt)
    assert "lumo.shop" in formats.rules("ad", BRIEF) and "GlowCup" in formats.rules("ad", BRIEF)


async def test_ad_script_uses_the_brief_and_marks_product_shots():
    p = storage.create(ProjectCreate(premise="launch film", format="ad", brief=BRIEF, genre="tech", target_seconds=60))
    outline = {**OUTLINE, "characters": [], "beats": ["hook", "problem", "reveal", "point", "result", "cta"]}
    llm = FakeLLM(outline, narrated())
    story = await script.generate_script(p, llm)
    system, user = llm.calls[0][0]["content"], llm.calls[0][1]["content"]
    assert "creative director" in system and "AD / PROMOTION" in user and "Get yours at lumo.shop" in user
    assert "AD / PROMOTION" in llm.calls[1][1]["content"]              # the shot list gets the rules too
    shots = [s for sc in story.scenes for s in sc.shots]
    assert story.characters == [] and all(s.product for s in shots)   # the visual names the product


def test_format_checks():
    o = OutlineDraft.model_validate({**OUTLINE, "characters": []})
    assert any("need 2-4 characters" in i for i in script.outline_issues(o))
    assert not any("characters" in i for i in script.outline_issues(o, "documentary"))
    long = ShotListDraft.model_validate(narrated(17, visual="A wide valley at dawn with mist over the river and "
                                                            "an old stone bridge"))
    assert script.shotlist_issues(long, set(), 17, "documentary") == []
    assert any("product" in i for i in script.shotlist_issues(long, set(), 17, "ad"))
    sparse = narrated(17)
    for sh in sparse["scenes"][0]["shots"][:10]:
        sh["dialogue"] = []
    assert any("narration" in i for i in script.shotlist_issues(ShotListDraft.model_validate(sparse), set(), 17,
                                                                  "story"))


def test_series_episodes_inherit_format_and_brief_files(monkeypatch):
    from app.main import app
    c = TestClient(app)
    s = storage.create_series(SeriesCreate(premise="campaign", format="ad", brief=BRIEF, episode_count=2))
    s.storyline = [EpisodePlan(number=1, title="One", synopsis="s", cliffhanger="c")]
    storage.save_series(s)
    r = c.post(f"/api/series/{s.id}/brief/photo", files={"file": ("mug.png", io.BytesIO(b"png"), "image/png")})
    assert r.status_code == 200, r.text
    photo = r.json()["brief"]["photos"][0]
    assert photo.startswith("product/photo_") and (storage.series_dir(s.id) / photo).is_file()
    assert c.post(f"/api/series/{s.id}/brief/logo", files={"file": ("x.gif", io.BytesIO(b"g"), "image/gif")}).status_code == 400
    ep = c.post(f"/api/series/{s.id}/episodes", json={"number": 1}).json()
    assert ep["format"] == "ad"
    project = storage.load(ep["id"])
    assert formats.brief_of(project).cta == BRIEF.cta and formats.product_photo(project).name == photo.split("/")[1]
    r = c.delete(f"/api/series/{s.id}/brief", params={"path": photo})
    assert r.json()["brief"]["photos"] == [] and (storage.series_dir(s.id) / photo).is_file()  # file kept


async def test_ad_keyframe_gets_the_product_picture(monkeypatch, tmp_path):
    from tests.test_scene_clips import project_with_media
    p = project_with_media()
    p.format, p.brief = "ad", BRIEF.model_copy(update={"photos": ["product/photo_1.png"]})
    pdir = storage.project_dir(p.id)
    (pdir / "product").mkdir()
    (pdir / "product" / "photo_1.png").write_bytes((pdir / "keyframes" / "k.png").read_bytes())
    sc = p.story.scenes[0]
    sh = sc.shots[0]
    sh.product, sh.characters = True, [p.story.characters[0].id]
    storage.save(p)
    sent = {}

    async def image(prompt, dest, *, refs=None, **_):
        sent.update(prompt=prompt, refs=refs)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((pdir / "keyframes" / "k.png").read_bytes())
    monkeypatch.setattr(server_media, "image", image)
    monkeypatch.setattr(visuals, "is_collage", lambda _p: None)
    await visuals._render_server_keyframe(p, sh, sc, {c.id: c for c in p.story.characters}, 0)
    assert sent["refs"][-1].name == "photo_1.png" and "Picture 2 (Lumo GlowCup)" in sent["prompt"]
    # SDXL path: the product is described in words
    text = visuals.shot_prompt(sh, sc, {c.id: c for c in p.story.characters}, "realistic",
                               product=visuals.product_phrase(p.brief))
    assert "the product GlowCup (a matte white smart mug" in text


def test_ad_assembly_ends_on_the_card(tmp_path):
    from tests.test_scene_clips import project_with_media
    p = project_with_media(mode="kenburns", shots=2)
    p.format, p.brief = "ad", BRIEF
    storage.save(p)
    rel = assemble._assemble_sync(p, lambda *_: None)
    out = storage.project_dir(p.id) / rel
    shots = sum(s.duration_s for sc in p.story.scenes for s in sc.shots)
    assert assemble.media_duration(out) == pytest.approx(shots + assemble.END_CARD_S, abs=0.15)
    assert "lumo.shop" in (storage.project_dir(p.id) / "render" / "endcard.ass").read_text(encoding="utf-8")


def test_music_follows_format_and_horror_genre():
    from tests.test_scene_clips import project_with_media
    p = project_with_media()
    p.genre = "horror"
    assert "eerie" in sound.music_tags(p)
    p.genre, p.format = "tech", "ad"
    assert "advertising" in sound.music_tags(p)


def test_narration_is_held_to_the_length():
    assert script.target_shot_count(60, narrated=True) < script.target_shot_count(60)
    long = ShotListDraft.model_validate(narrated(11))     # 11 lines x 15 words = 165 words
    assert any("spoken text is 165 words" in i for i in script.shotlist_issues(long, set(), 11, "story", target_s=30))
    assert not any("spoken text" in i for i in script.shotlist_issues(long, set(), 11, "story", target_s=60))
