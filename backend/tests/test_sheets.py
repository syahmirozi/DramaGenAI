"""Reference sheets: looks, tags fallback, location matching, episode refs and keyframe wiring."""
import pytest

from app import config, storage, workflows
from app.pipeline import sheets, visuals
from app.schemas import Look, ProjectCreate
from tests.test_series import FakeComfy, add_episode, outlined


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    config.PROJECTS_DIR.mkdir()


def test_looks_and_prompts():
    from tests.test_series import MIA
    from app.schemas import Character
    c = Character(**MIA, voice="af_heart", body_tags="long black hair, brown eyes", outfit_tags="red dress")
    c.looks.append(Look(id="kid", name="Age 6", wardrobe="yellow raincoat", appearance="six-year-old girl, pigtails"))
    assert [lk.id for lk in sheets.looks_of(c)] == ["default", "kid"]
    assert sheets.person_prompt(c, sheets.look_of(c, None), "anime") == "1girl, long black hair, brown eyes, red dress"
    kid = sheets.look_of(c, "kid")
    assert "pigtails" in sheets.person_prompt(c, kid, "anime") and "yellow raincoat" in sheets.person_prompt(c, kid, "anime")
    assert sheets.look_of(c, "gone").id == "default"
    assert "from behind" in sheets.view_prompt(c, kid, "anime", "back")
    assert "studio backdrop" in sheets.view_prompt(c, kid, "realistic", "face")


def test_keyframe_workflow_regions_and_body_refs():
    wf = workflows.keyframe("anime", "x", 1, "p", ["a.png", None], ref_start=0.3,
                            regions=["1girl, red dress", "1boy, blue coat"], body_refs=["a_body.png", "b_body.png"])
    classes = [n["class_type"] for n in wf.values()]
    assert classes.count("ConditioningSetMask") == 2 and classes.count("ConditioningCombine") == 2
    ipas = [n["inputs"] for n in wf.values() if n["class_type"] == "IPAdapterAdvanced"]
    assert len(ipas) == 3  # one face (second person has none) + two outfit refs
    loaders = [n["inputs"]["ipadapter_file"] for n in wf.values() if n["class_type"] == "IPAdapterModelLoader"]
    assert loaders == [workflows.IPA_FACE, workflows.IPA_PLUS]


async def test_episode_refs_render_looks_and_link_locations():
    s = await outlined(2)
    ep = add_episode(s, 1, story_synopsis="x")
    s = storage.load_series(s.id)
    s.characters[0].looks.append(Look(id="flash", name="Flashback", wardrobe="school uniform"))
    storage.save_series(s)
    sc = ep.story.scenes[0]
    sc.looks = {"c1": "flash"}
    for sh in sc.shots:
        sh.characters = ["c1"]
    for other in ep.story.scenes[1:]:
        other.location = sc.location.upper() + "  "   # same place, different spelling
        for sh in other.shots:
            sh.characters = []
    storage.save(ep)
    comfy = FakeComfy()
    await sheets.ensure_episode_refs(ep, comfy=comfy)
    assert len(comfy.workflows) == 3                      # only the flashback look of c1
    s = storage.load_series(s.id)
    assert len(s.locations) == 1 and s.locations[0].tags  # matched by normalized name, tags from description
    lk = s.characters[0].looks[0]
    assert lk.sheet["face"] and (storage.series_dir(s.id) / lk.sheet["front"]).is_file()
    ep = storage.load(ep.id)
    assert all(x.location_id == "l1" for x in ep.story.scenes)
    elk = ep.story.characters[0].looks[0]
    assert elk.sheet == lk.sheet and (storage.project_dir(ep.id) / elk.sheet["face"]).is_file()


async def test_keyframes_use_sheet_refs_and_regions(monkeypatch):
    monkeypatch.setattr(visuals, "is_collage", lambda p: None)
    p = storage.create(ProjectCreate(premise="x", style="anime"))
    from tests.test_media import story
    p.story = story(2)
    storage.save(p)
    comfy = FakeComfy()

    class VL:
        async def chat_json(self, *a, **kw):
            raise visuals.LLMError("no QC in tests")

        async def unload(self):
            pass

    await visuals.generate_keyframes(p, comfy=comfy, vl=VL())
    p = storage.load(p.id)
    assert all(c.sheet.get("face") for c in p.story.characters if any(c.id in s.characters for sc in p.story.scenes for s in sc.shots))
    kf = [w for w in comfy.workflows if any(n["class_type"] == "EmptyLatentImage" and n["inputs"]["width"] == workflows.KEYFRAME_W
                                            for n in w.values()) and any(n["class_type"] == "ConditioningCombine" for n in w.values())]
    assert kf, "keyframes carry per-person region prompts"
    assert any(u.endswith("_default_front.png") for u in comfy.uploads)


async def test_episode_takes_a_regenerated_series_sheet_but_keeps_its_own():
    """A sheet the episode copied from the series is replaced when the series sheet is redone; a sheet the
    episode rendered itself (files only in the episode folder) stays."""
    from tests.test_series import add_episode, outlined
    s = await outlined(3)
    sdir = storage.series_dir(s.id)

    def sheet(base, cid, seed):
        rels = {v: f"characters/{cid}_default_{v}_{seed}.png" for v in ("face", "front", "back")}
        for rel in rels.values():
            (base / rel).parent.mkdir(parents=True, exist_ok=True)
            (base / rel).write_bytes(b"png")
        return rels
    c1, c2 = s.characters[0], s.characters[1]
    c1.sheet = sheet(sdir, c1.id, 1)
    c2.sheet = sheet(sdir, c2.id, 1)
    storage.save_series(s)
    ep = add_episode(s, 1, "synopsis")
    sheets.sync_refs(s, ep)                       # first copy into the episode
    pdir = storage.project_dir(ep.id)
    ep_c2 = next(c for c in ep.story.characters if c.id == c2.id)
    ep_c2.sheet = sheet(pdir, c2.id, 7)           # an episode-only look for c2
    c1.sheet = sheet(sdir, c1.id, 2)              # the series redoes c1's sheet
    sheets.sync_refs(s, ep)
    chars = {c.id: c for c in ep.story.characters}
    assert chars[c1.id].sheet["front"].endswith("_2.png") and (pdir / chars[c1.id].sheet["front"]).is_file()
    assert chars[c2.id].sheet["front"].endswith("_7.png")
