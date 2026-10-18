import json

import pytest
from fastapi.testclient import TestClient

from app import config, storage
from app.ollama_client import LLMError
from app.pipeline import script
from app.schemas import OutlineDraft, ProjectCreate, ShotListDraft

OUTLINE = {
    "title": "Rain Check", "logline": "l", "synopsis": "s", "hook": "h", "twist": "t", "cliffhanger": "c",
    "beats": ["Mia waits in the rain", "Leo arrives late", "they argue", "Mia slaps Leo",
              "Leo reveals a ring", "Mia walks away"],
    "characters": [
        {"id": "c1", "name": "Mia", "gender": "female", "age": 24, "role": "heroine", "personality": "p",
         "appearance": "young East Asian woman, long black hair, sharp eyes, slim build, small mole", "wardrobe": "red coat"},
        {"id": "c2", "name": "Leo", "gender": "male", "age": 27, "role": "love interest", "personality": "p",
         "appearance": "tall Caucasian man, short brown hair, stubble, broad shoulders, green eyes", "wardrobe": "black suit"},
    ],
}


VISUAL = "Mia stands in the rain under a flickering neon sign, jaw clenched, tears mixing with rain, cold blue light"
MOTION = "she steps forward and grabs his arm, slow push-in"


def shot(chars, lines, visual=VISUAL):
    return {"shot_type": "close-up", "characters": chars, "visual": visual, "motion": MOTION,
            "dialogue": [{"character_id": c, "text": t, "emotion": "angry"} for c, t in lines]}


def shotlist(n=17, speaker="c1"):
    half = n // 2
    scene = lambda k: {"location": "street", "time_of_day": "night", "mood": "tense",
                       "shots": [shot(["c1"], [(speaker, "You said you would come back.")]) for _ in range(k)]}
    return {"scenes": [scene(half), scene(n - half)]}


class FakeLLM:
    """Returns queued responses; records the messages it was sent."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    async def chat_json(self, messages, schema, **_):
        self.calls.append(list(messages))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return schema.model_validate(r), json.dumps(r)


@pytest.fixture(autouse=True)
def tmp_projects(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path)

    async def no_free():
        pass
    monkeypatch.setattr(script, "free_comfy", no_free)


def make_project(seconds=60):
    return storage.create(ProjectCreate(premise="x", target_seconds=seconds))


async def test_generate_script_happy_path():
    llm = FakeLLM(OUTLINE, shotlist())
    story = await script.generate_script(make_project(), llm)
    assert [c.voice for c in story.characters] == ["af_heart", "am_michael"]
    shots = [s for sc in story.scenes for s in sc.shots]
    assert len(shots) == 17 and shots[0].id == "s01" and shots[-1].id == "s17"
    assert all(config.SHOT_MIN_S <= s.duration_s <= config.SHOT_MAX_S for s in shots)
    assert story.duration_s >= 60 * 0.95  # stretched to target


def test_outline_flags_character_missing_from_beats():
    o = OutlineDraft.model_validate({**OUTLINE, "beats": ["Mia waits"] * 6})
    assert any("Leo never appears" in i for i in script.outline_issues(o))


async def test_retry_feeds_back_issues():
    llm = FakeLLM(OUTLINE, shotlist(speaker="c9"), shotlist())
    await script.generate_script(make_project(), llm)
    feedback = llm.calls[2][-1]["content"]
    assert "unknown speaker 'c9'" in feedback


async def test_invalid_json_then_success():
    llm = FakeLLM(LLMError("bad"), OUTLINE, shotlist())
    story = await script.generate_script(make_project(), llm)
    assert story.title == "Rain Check"


async def test_lenient_repair_after_last_attempt():
    bad = shotlist(speaker="ghost")
    llm = FakeLLM(OUTLINE, bad, bad, bad)
    story = await script.generate_script(make_project(), llm)
    assert story.scenes[0].shots[0].dialogue[0].character_id == "narrator"


def test_shotlist_issues_counts():
    ids = {"c1", "c2"}
    assert script.shotlist_issues(ShotListDraft.model_validate(shotlist(3)), ids, 17)
    assert not script.shotlist_issues(ShotListDraft.model_validate(shotlist(17)), ids, 17)


def test_static_motion_and_single_scene_flagged():
    s = shotlist(17)
    for sc in s["scenes"]:
        for sh in sc["shots"]:
            sh["motion"] = "Static"
    s = {"scenes": [{**s["scenes"][0], "shots": s["scenes"][0]["shots"] + s["scenes"][1]["shots"]}]}
    issues = " ".join(script.shotlist_issues(ShotListDraft.model_validate(s), {"c1", "c2"}, 17))
    assert "vague `motion`" in issues and "2-4 scenes" in issues


def test_named_characters_added_to_shot():
    s = shotlist(4)
    s["scenes"][0]["shots"][0]["visual"] = "Leo watches Mia from the doorway, half in shadow"
    story = script.build_story(OutlineDraft.model_validate(OUTLINE), ShotListDraft.model_validate(s))
    assert story.scenes[0].shots[0].characters == ["c1", "c2"]


def test_outline_issues():
    o = OutlineDraft.model_validate({**OUTLINE, "characters": OUTLINE["characters"][:1]})
    assert any("2-4 characters" in i for i in script.outline_issues(o))


def test_long_dialogue_extends_duration():
    from app.schemas import Line
    long = [Line(character_id="c1", text=" ".join(["word"] * 30), emotion="x")]
    assert script.estimate_duration("close-up", long) > config.SHOT_MAX_S


def test_api_create_and_edit(monkeypatch):
    from app.main import app
    with TestClient(app) as client:
        p = client.post("/api/projects", json={"premise": "a CEO's secret twin"}).json()
        assert client.get(f"/api/projects/{p['id']}").json()["premise"] == "a CEO's secret twin"
        story = script.build_story(OutlineDraft.model_validate(OUTLINE), ShotListDraft.model_validate(shotlist(4)))
        story.title = "Edited"
        r = client.put(f"/api/projects/{p['id']}/story", json=story.model_dump())
        assert r.status_code == 200 and r.json()["story"]["title"] == "Edited"
        assert client.get("/api/projects/nope-nope").status_code == 404
