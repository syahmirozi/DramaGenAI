import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import config, metrics, ollama_client, storage
from app.jobs import manager
from app.pipeline import runner, script, series as sp, sheets
from app.schemas import (Character, OutlineDraft, ProjectCreate, SeriesCreate, ShotListDraft)

MIA = {"id": "c1", "name": "Mia Chen", "gender": "female", "age": 24, "role": "heroine", "personality": "proud",
       "appearance": "young East Asian woman, long black hair, sharp eyes, slim build, small mole", "wardrobe": "red coat"}
LEO = {"id": "c2", "name": "Leo Hart", "gender": "male", "age": 27, "role": "love interest", "personality": "cold",
       "appearance": "tall Caucasian man, short brown hair, stubble, broad shoulders, green eyes", "wardrobe": "black suit"}
ANA = {"id": "c3", "name": "Ana Cruz", "gender": "female", "age": 40, "role": "doctor", "personality": "calm",
       "appearance": "middle-aged Latina woman, short grey-streaked hair, round glasses, warm brown eyes",
       "wardrobe": "white lab coat"}


def plan(n, who="Mia"):
    return {"number": n, "title": f"Plan {n}",
            "synopsis": f"{who} confronts Leo at the gala in episode {n}. She exposes a lie in front of everyone. "
                        "He storms out and the guests whisper.",
            "cliffhanger": f"A stranger hands {who} a photo of her dead mother, alive (ep {n})"}


def bible(n, first=1, **kw):
    return {"title": "Gala of Lies", "logline": "Mia Chen takes revenge on Leo Hart", "synopsis": "season arc",
            "characters": [MIA, LEO], "storyline": [plan(i) for i in range(first, first + n)], **kw}


def storyline(first, n):
    return {"storyline": [plan(i) for i in range(first, first + n)]}


VISUAL = "Mia stands in the rain under a flickering neon sign, jaw clenched, tears mixing with rain, cold blue light"
MOTION = "she steps forward and grabs his arm, slow push-in"


def shot(chars, lines):
    return {"shot_type": "close-up", "characters": chars, "visual": VISUAL, "motion": MOTION,
            "dialogue": [{"character_id": c, "text": t, "emotion": "angry"} for c, t in lines]}


def shotlist(n=17, extra=None):
    shots = [shot(["c1"], [("c1", "You said you would come back.")]) for _ in range(n)]
    if extra:
        shots[-1] = extra
    half = n // 2
    sc = lambda s: {"location": "street", "time_of_day": "night", "mood": "tense", "shots": s}
    return {"scenes": [sc(shots[:half]), sc(shots[half:])]}


def ep_outline(new=(), **kw):
    return {"title": "Ep Title", "logline": "l", "synopsis": "Mia corners Leo in the hospital.", "hook": "h",
            "twist": "t", "cliffhanger": "Leo collapses on the hospital floor",
            "beats": ["Mia storms into the hospital", "Leo lies to Mia", "Ana Cruz reveals the test results",
                      "Mia slaps Leo", "Leo smirks", "Leo collapses"],
            "new_characters": list(new), **kw}


SOLO = ["Mia waits in the rain", "Mia calls her sister", "Mia burns the letter", "Mia runs to the car",
        "Mia finds the key", "Mia screams at the sky"]


class FakeLLM:
    model = "fake"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    async def chat_json(self, messages, schema, **_):
        self.calls.append(list(messages))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return schema.model_validate(r), json.dumps(r)


class FakeComfy:
    def __init__(self):
        self.workflows, self.uploads = [], []

    async def upload(self, path, name=None):
        assert path.is_file()
        self.uploads.append(name)
        return f"dramagen/{name}"

    async def run(self, wf, **_):
        self.workflows.append(wf)
        return [{"filename": "x.png", "subfolder": "", "type": "output"}]

    async def download(self, f, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"\x89PNG fake")
        return dest

    async def free(self):
        pass


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    config.PROJECTS_DIR.mkdir()

    async def noop(*_a, **_k):
        pass
    monkeypatch.setattr(script, "free_comfy", noop)
    monkeypatch.setattr(sp, "free_comfy", noop)
    monkeypatch.setattr(ollama_client.Ollama, "unload", noop)


@pytest.fixture
def client(monkeypatch):
    # fresh queue per app instance (an asyncio.Queue binds to the first loop that waits on it)
    monkeypatch.setattr(manager, "_queue", asyncio.Queue())
    monkeypatch.setattr(manager, "jobs", {})
    from app.main import app
    with TestClient(app) as c:
        yield c


def wait_job(client, job_id, timeout=10):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["status"] not in ("queued", "running"):
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def make_series(n=3, **kw):
    return storage.create_series(SeriesCreate(premise="revenge at a gala", episode_count=n, **kw))


async def outlined(n=3):
    s = make_series(n)
    return await sp.generate_outline(s, FakeLLM(bible(n)))


# ---------- bible ----------

async def test_outline_saves_bible():
    s = await outlined(3)
    saved = storage.load_series(s.id)
    assert saved.title == "Gala of Lies"
    assert [c.voice for c in saved.characters] == ["af_heart", "am_michael"]
    assert [e.number for e in saved.storyline] == [1, 2, 3]
    recs = [r for r in metrics.read() if r.get("stage") == "series_outline"]
    assert recs and recs[0]["model"] == "ollama:fake" and recs[0]["attempts"] == 1


async def test_storyline_count_enforced_by_feedback():
    s = make_series(3)
    llm = FakeLLM(bible(2), bible(3))
    s = await sp.generate_outline(s, llm)
    assert "exactly 3 entries" in llm.calls[1][-1]["content"]
    assert len(s.storyline) == 3


def test_outline_issues_cover_names_and_cliffhangers():
    from app.schemas import SeriesOutlineDraft
    b = bible(2)
    b["storyline"][0]["synopsis"] = "Someone does something somewhere at night, and it goes badly for everyone there."
    b["storyline"][1]["cliffhanger"] = "end"
    b["characters"] = [MIA, {**LEO, "id": "c1"}]
    issues = " ".join(sp.series_outline_issues(SeriesOutlineDraft.model_validate(b), 2))
    assert "names no character" in issues and "real cliffhanger" in issues and "c1, c2" in issues


async def test_long_series_written_in_chunks():
    s = make_series(14)
    llm = FakeLLM(bible(8), storyline(9, 6))
    s = await sp.generate_outline(s, llm)
    assert [e.number for e in s.storyline] == list(range(1, 15))
    assert "first 8 of 14" in llm.calls[0][1]["content"]
    assert "season finale" in llm.calls[1][1]["content"]


async def test_short_storyline_is_completed():
    s = make_series(4)
    bad = bible(2)
    s = await sp.generate_outline(s, FakeLLM(bad, bad, bad, storyline(3, 2)))
    assert [e.number for e in s.storyline] == [1, 2, 3, 4]


async def test_extend():
    s = await outlined(3)
    llm = FakeLLM(storyline(4, 2))
    s = await sp.extend(s, 2, llm)
    assert [e.number for e in s.storyline] == [1, 2, 3, 4, 5] and s.episode_count == 5
    prompt = llm.calls[0][1]["content"]
    assert "numbered 4 to 5" in prompt and "photo of her dead mother, alive (ep 3)" in prompt


# ---------- images ----------

async def test_series_portraits_and_cover():
    s = await outlined(2)
    comfy = FakeComfy()
    await sp.generate_cover(s, comfy=comfy)
    s = storage.load_series(s.id)
    sdir = storage.series_dir(s.id)
    assert all(c.portrait and (sdir / c.portrait).is_file() for c in s.characters)
    assert s.cover == f"covers/{s.cover_seed}.png" and (sdir / s.cover).is_file()
    cover_wf = comfy.workflows[-1]
    classes = [n["class_type"] for n in cover_wf.values()]
    assert classes.count("IPAdapterAdvanced") == 2
    neg = next(n["inputs"]["text"] for n in cover_wf.values() if n["class_type"] == "CLIPTextEncode"
               and "typography" in n["inputs"]["text"])
    assert "watermark" in neg
    assert "Mia" not in s.cover_prompt and "key art poster" in s.cover_prompt
    stages = [r["stage"] for r in metrics.read() if r["type"] == "step"]
    assert stages.count("sheets") == 6 and "cover" in stages   # face, front, back per character
    assert all(c.sheet.keys() >= {"face", "front", "back"} and c.portrait == c.sheet["face"] for c in s.characters)
    assert all(c.body_tags and c.outfit_tags for c in s.characters)  # LLM unavailable: from the descriptions


# ---------- episodes ----------

def add_episode(s, n, story_synopsis=None):
    p = storage.create(ProjectCreate(premise=f"plan {n}"), series_id=s.id, episode_number=n)
    if story_synopsis:
        o = OutlineDraft(title=f"Written {n}", logline="l", synopsis=story_synopsis, hook="h", twist="t",
                         cliffhanger=f"written cliff {n}", beats=["b"] * 6, characters=[MIA, LEO])
        p.story = script.build_story(o, ShotListDraft.model_validate(shotlist(4)))
        storage.save(p)
    return p


async def test_episode_script_uses_series_context():
    s = await outlined(3)
    sdir = storage.series_dir(s.id)
    (sdir / "characters").mkdir()
    (sdir / "characters/c1_5.png").write_bytes(b"png")
    s.characters[0].portrait, s.characters[0].portrait_seed = "characters/c1_5.png", 5
    storage.save_series(s)
    add_episode(s, 1, story_synopsis="EP1 ACTUAL SYNOPSIS")
    ep2 = add_episode(s, 2)

    extra = shot(["c3"], [("c3", "The results are not what you think.")])
    llm = FakeLLM(ep_outline(new=[ANA]), shotlist(extra=extra))
    story = await sp.generate_episode_script(ep2, llm)

    prompt = llm.calls[0][1]["content"]
    assert "EP1 ACTUAL SYNOPSIS" in prompt and "written cliff 1" in prompt      # recap uses the written episode
    assert "Plan 2" in prompt and "NEXT EPISODE (3, for setup only" in prompt
    assert "c3, c4" in prompt                                                   # ids for new characters
    chars = {c.id: c for c in story.characters}
    assert chars["c1"].voice == "af_heart" and chars["c2"].voice == "am_michael"
    assert chars["c3"].voice == "af_bella"                                       # continues the female rotation
    assert chars["c1"].portrait == "characters/c1_5.png"
    assert (storage.project_dir(ep2.id) / "characters/c1_5.png").is_file()
    saved = storage.load_series(s.id)
    assert [(c.id, c.introduced_in) for c in saved.characters] == [("c1", None), ("c2", None), ("c3", 2)]
    assert [r["item"] for r in metrics.read() if r.get("stage") == "script"] == ["outline", "shotlist"]


async def test_new_character_ids_repaired_and_rerun_prunes():
    s = await outlined(2)
    ep1 = add_episode(s, 1)
    clash = {**ANA, "id": "c1"}
    extra = shot(["c3"], [("c3", "Sit down, please.")])
    llm = FakeLLM(ep_outline(new=[clash]), ep_outline(new=[clash]), ep_outline(new=[clash]),
                  shotlist(extra=extra))
    story = await sp.generate_episode_script(ep1, llm)
    assert "new character ids must be ['c3']" in llm.calls[1][-1]["content"]
    assert "c3" in {c.id for c in story.characters}
    # regenerate without the new character: the stale c3 (no portrait, unused elsewhere) is dropped
    await sp.generate_episode_script(ep1, FakeLLM(ep_outline(beats=SOLO), shotlist()))
    assert [c.id for c in storage.load_series(s.id).characters] == ["c1", "c2"]


async def test_repeated_beats_flagged_and_title_prefix_stripped():
    s = await outlined(2)
    ep1 = add_episode(s, 1)
    dup = ep_outline(beats=SOLO[:5] + ["Mia waits in the rain"], title="Episode 1: Rain")
    llm = FakeLLM(dup, ep_outline(beats=SOLO, title="EP 1 - Rain"), shotlist())
    story = await sp.generate_episode_script(ep1, llm)
    assert "beat 6 repeats" in llm.calls[1][-1]["content"]
    assert story.title == "Rain"


async def test_runner_dispatch(monkeypatch):
    s = await outlined(2)
    ep1 = add_episode(s, 1)
    monkeypatch.setattr(script, "script_llm", lambda: FakeLLM(ep_outline(beats=SOLO), shotlist()))

    async def prog(*_):
        pass
    await runner.run_stage(ep1.id, "script", prog)
    assert storage.load(ep1.id).story.title == "Ep Title"
    # standalone projects keep the plain flow
    from tests.test_script import OUTLINE, shotlist as plain_shotlist
    p = storage.create(ProjectCreate(premise="x"))
    monkeypatch.setattr(script, "script_llm", lambda: FakeLLM(OUTLINE, plain_shotlist()))
    await runner.run_stage(p.id, "script", prog)
    assert storage.load(p.id).story.title == "Rain Check"


async def test_ensure_episode_refs_keeps_overrides():
    s = await outlined(2)
    ep = add_episode(s, 1, story_synopsis="x")
    pdir = storage.project_dir(ep.id)
    (pdir / "characters").mkdir()
    (pdir / "characters/c2_override.png").write_bytes(b"png")
    ep.story.characters[1].portrait = "characters/c2_override.png"
    for sh in ep.story.scenes[0].shots:
        sh.characters = ["c1", "c2"]
    storage.save(ep)
    comfy = FakeComfy()
    await sheets.ensure_episode_refs(ep, comfy=comfy)
    assert len(comfy.workflows) == 3                     # only c1's sheet (face, front, back), at series level
    sc = storage.load_series(s.id).characters[0]
    assert sc.portrait and (storage.series_dir(s.id) / sc.portrait).is_file()
    ep = storage.load(ep.id)
    assert ep.story.characters[0].portrait == sc.portrait and (pdir / sc.portrait).is_file()
    assert ep.story.characters[1].portrait == "characters/c2_override.png"


# ---------- API ----------

def test_api_series_flow(client, monkeypatch):
    monkeypatch.setattr(script, "script_llm", lambda: FakeLLM(bible(3)))
    s = client.post("/api/series", json={"premise": "revenge at a gala", "episode_count": 3}).json()
    assert s["title"] is None
    job = client.post(f"/api/series/{s['id']}/run/outline", json={}).json()
    assert job["project_id"] == s["id"]
    assert wait_job(client, job["id"])["status"] == "done"
    d = client.get(f"/api/series/{s['id']}").json()
    assert d["title"] == "Gala of Lies" and len(d["storyline"]) == 3 and d["episodes"] == []

    ep = client.post(f"/api/series/{s['id']}/episodes", json={}).json()
    assert ep["id"] == f"{s['id']}-ep01" and ep["series_id"] == s["id"] and ep["episode_number"] == 1
    assert ep["publish"]["title"] == "Gala of Lies — EP 1: Plan 1"
    assert ep["target_seconds"] == 60 and ep["premise"].startswith("Mia confronts Leo")
    assert (config.PROJECTS_DIR / s["id"] / "episodes" / "ep01" / "project.json").is_file()
    assert client.post(f"/api/series/{s['id']}/episodes", json={"number": 1}).status_code == 409
    assert client.post(f"/api/series/{s['id']}/episodes", json={"number": 9}).status_code == 400
    ep2 = client.post(f"/api/series/{s['id']}/episodes", json={"video_mode": "ltx23"}).json()
    assert ep2["episode_number"] == 2 and ep2["video_mode"] == "ltx23"
    assert client.get(f"/api/projects/{ep2['id']}").json()["id"] == ep2["id"]

    d = client.get(f"/api/series/{s['id']}").json()
    assert [(e["number"], e["title"], e["has_script"]) for e in d["episodes"]] == [(1, "Plan 1", False),
                                                                                (2, "Plan 2", False)]
    assert [x["id"] for x in client.get("/api/series").json()] == [s["id"]]
    assert all(p["series_id"] is None for p in client.get("/api/projects").json())  # episodes not standalone

    r = client.put(f"/api/series/{s['id']}", json={"title": "New Title", "logline": None})
    assert r.status_code == 200 and r.json()["title"] == "New Title" and r.json()["logline"]
    assert client.get("/api/series/nope000000").status_code == 404
    assert client.post(f"/api/series/{s['id']}/run/bogus").status_code == 400


def test_api_cover_upload_and_listing(client):
    s = make_series()
    r = client.post(f"/api/series/{s.id}/cover", files={"file": ("poster.webp", b"RIFFfake", "image/webp")})
    assert r.status_code == 200
    cover = r.json()["cover"]
    assert cover.startswith("covers/upload_") and cover.endswith(".webp")
    assert client.get(f"/api/series/{s.id}/covers").json() == [cover]
    assert client.post(f"/api/series/{s.id}/cover",
                       files={"file": ("x.gif", b"GIF", "image/gif")}).status_code == 400
    assert client.put(f"/api/series/{s.id}", json={"cover": "../../etc.png"}).status_code == 400
    assert client.put(f"/api/series/{s.id}", json={"cover": cover}).json()["cover"] == cover


async def test_api_sync_characters(client):
    s = await outlined(2)
    sdir = storage.series_dir(s.id)
    (sdir / "characters").mkdir()
    (sdir / "characters/c1_7.png").write_bytes(b"png")
    s.characters[0].portrait, s.characters[0].appearance = "characters/c1_7.png", "new look " * 5
    s.characters.append(Character(**ANA, voice="af_bella", introduced_in=2))   # later episode: not synced
    storage.save_series(s)
    ep = add_episode(s, 1, story_synopsis="x")
    shots_before = ep.story.model_dump()["scenes"]
    r = client.post(f"/api/projects/{ep.id}/sync-characters")
    assert r.status_code == 200
    chars = {c["id"]: c for c in r.json()["story"]["characters"]}
    assert set(chars) == {"c1", "c2"}
    assert chars["c1"]["appearance"].startswith("new look") and chars["c1"]["portrait"] == "characters/c1_7.png"
    assert (storage.project_dir(ep.id) / "characters/c1_7.png").is_file()
    assert r.json()["story"]["scenes"] == shots_before
    standalone = storage.create(ProjectCreate(premise="x"))
    assert client.post(f"/api/projects/{standalone.id}/sync-characters").status_code == 400


# ---------- standalone → series ----------

def _standalone_with_media():
    from tests.test_script import OUTLINE, shotlist as std_shotlist
    p = storage.create(ProjectCreate(premise="rain", target_seconds=30, video_mode="kenburns"))
    p.story = script.build_story(OutlineDraft.model_validate(OUTLINE), ShotListDraft.model_validate(std_shotlist(4)))
    d = storage.project_dir(p.id)
    for rel in ("characters/c1_5.png", "keyframes/s01_9.png", "render/seg_s01.mp4", "output/x.mp4"):
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_bytes(b"x")
    p.story.characters[0].portrait, p.story.characters[0].portrait_seed = "characters/c1_5.png", 5
    p.story.scenes[0].shots[0].keyframe = "keyframes/s01_9.png"
    p.output = "output/x.mp4"
    return storage.save(p)


def test_convert_standalone_to_series(client):
    p = _standalone_with_media()
    before = (storage.project_dir(p.id) / "project.json").read_text(encoding="utf-8")
    r = client.post(f"/api/projects/{p.id}/convert-to-series", json={})
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["title"] == "Rain Check" and len(s["storyline"]) == 1 and s["episode_count"] == 1
    assert [c["id"] for c in s["characters"]] == ["c1", "c2"]
    assert (storage.series_dir(s["id"]) / "characters/c1_5.png").is_file()
    assert s["characters"][1]["portrait"] is None
    ep = storage.load(storage.episode_id(s["id"], 1))
    assert ep.series_id == s["id"] and ep.episode_number == 1 and ep.output == "output/x.mp4"
    ed = storage.project_dir(ep.id)
    assert (ed / "keyframes/s01_9.png").is_file() and (ed / "characters/c1_5.png").is_file()
    assert not (ed / "render").exists()
    assert s["episodes"][0]["id"] == ep.id and s["episodes"][0]["keyframes"] == 1
    # original untouched and still listed as standalone
    assert (storage.project_dir(p.id) / "project.json").read_text(encoding="utf-8") == before
    assert [x.id for x in storage.list_all()] == [p.id]
    # an episode can't be converted again; a project without a script can't either
    assert client.post(f"/api/projects/{ep.id}/convert-to-series").status_code == 400
    bare = storage.create(ProjectCreate(premise="x"))
    assert client.post(f"/api/projects/{bare.id}/convert-to-series").status_code == 400


def test_convert_queues_extend(client, monkeypatch):
    p = _standalone_with_media()
    calls = []

    async def fake_extend(series, count, llm=None, progress=None):
        calls.append(count)
    monkeypatch.setattr(sp, "extend", fake_extend)
    s = client.post(f"/api/projects/{p.id}/convert-to-series", json={"plan_more": 5}).json()
    job = next(j for j in client.get("/api/jobs").json() if j["project_id"] == s["id"])
    assert wait_job(client, job["id"])["status"] == "done" and calls == [5]
