"""Metrics instrumentation, analytics summary/backfill/inventory, models, system and logs."""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app import config, metrics, routes_insights, storage
from app.jobs import JobManager
from app.schemas import ProjectCreate, SeriesCreate
from tests.test_media import story


@pytest.fixture(autouse=True)
def tmp_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    (tmp_path / "projects").mkdir()
    routes_insights._size_cache.clear()
    routes_insights._compare_cache.clear()


@pytest.fixture
def client():
    from app.main import app
    return TestClient(app)


def test_job_manager_records_job_and_steps():
    async def main():
        jm = JobManager()
        jm.start()

        async def ok(progress):
            await progress("half", 0.5)
            metrics.step("clips", "p1", model="wan5b", seconds=1.5, item="s01")
            await asyncio.to_thread(lambda: metrics.step("voices", "p1", model="kokoro:af_heart", seconds=0.2))

        async def bad(progress):
            raise RuntimeError("boom")

        a = jm.submit("p1", "clips", ok)
        b = jm.submit("p1", "assemble", bad)
        for _ in range(200):
            if jm.jobs[b.id].status in ("done", "error"):
                break
            await asyncio.sleep(0.01)
        await jm.stop()
        return a, b, jm

    a, b, jm = asyncio.run(main())
    assert jm.jobs[a.id].status == "done" and jm.jobs[a.id].started_at and jm.jobs[a.id].finished_at
    recs = metrics.read()
    steps = [r for r in recs if r["type"] == "step"]
    assert [s["job_id"] for s in steps] == [a.id, a.id]  # contextvar reached the task and to_thread
    jobs = {r["job_id"]: r for r in recs if r["type"] == "job"}
    assert jobs[a.id]["status"] == "done" and jobs[a.id]["kind"] == "clips" and jobs[a.id]["queued_s"] >= 0
    assert jobs[b.id]["status"] == "error" and "boom" in jobs[b.id]["error"]
    assert metrics.current_job.get() is None


def test_timed_records_failure():
    with pytest.raises(ValueError):
        with metrics.timed("keyframes", "p1", model="ckpt", item="s01"):
            raise ValueError("x")
    assert metrics.read()[-1]["ok"] is False


def _seed_metrics():
    metrics.record("job", job_id="j1", kind="all", status="done", project_id="aaaaaaaaaa-ep01", queued_s=1, run_s=100)
    metrics.record("job", job_id="j2", kind="clips", status="error", project_id="bbbbbbbbbb", queued_s=0, run_s=5,
                   error="RuntimeError: x")
    metrics.step("clips", "aaaaaaaaaa-ep01", model="ltx23", seconds=400, item="s01", job_id="j1")
    metrics.step("clips", "aaaaaaaaaa-ep01", model="ltx23", seconds=200, item="s02", job_id="j1")
    metrics.step("qc", "aaaaaaaaaa-ep01", model=config.VISION_MODEL, seconds=3, item="s01", score=7, job_id="j1")
    metrics.step("clips", "bbbbbbbbbb", model="wan5b", seconds=50, item="s01", ok=False, job_id="j2")


def test_summary_aggregates_and_filters(client):
    _seed_metrics()
    s = client.get("/api/analytics/summary").json()
    assert s["totals"]["jobs"] == 2 and s["totals"]["done"] == 1 and s["totals"]["error"] == 1
    assert s["totals"]["run_s"] == 105 and s["totals"]["steps"] == 4
    ltx = next(m for m in s["by_model"] if m["model"] == "ltx23")
    assert ltx["count"] == 2 and ltx["avg_s"] == 300
    assert not any(m["model"] == "wan5b" for m in s["by_model"])  # failed steps don't count in averages
    assert next(x for x in s["by_stage"] if x["stage"] == "clips")["count"] == 3
    assert next(q for q in s["qc"] if q["score"] == 7)["count"] == 1 and len(s["qc"]) == 10
    assert s["recent_jobs"][0]["job_id"] == "j2" and len(s["errors"]) == 2
    assert sum(d["jobs"] for d in s["daily"]) == 2
    ep = next(p for p in s["projects"] if p["project_id"] == "aaaaaaaaaa-ep01")
    assert ep["series_id"] == "aaaaaaaaaa" and ep["episode_number"] == 1 and "EP 1" in ep["title"]

    f = client.get("/api/analytics/summary", params={"series_id": "aaaaaaaaaa"}).json()
    assert f["totals"]["jobs"] == 1 and f["totals"]["steps"] == 3
    f = client.get("/api/analytics/summary", params={"project_id": "bbbbbbbbbb"}).json()
    assert f["totals"]["jobs"] == 1 and f["by_model"] == []
    f = client.get("/api/analytics/summary", params={"days": 1}).json()
    assert f["totals"]["jobs"] == 2

    ev = client.get("/api/analytics/events", params={"type": "job"}).json()
    assert [e["job_id"] for e in ev] == ["j2", "j1"]


def test_summary_titles_and_qc_fallback(client):
    sr = storage.create_series(SeriesCreate(premise="x"))
    sr.title = "Moon Bride"
    storage.save_series(sr)
    ep = storage.create(ProjectCreate(premise="x"), series_id=sr.id, episode_number=2)
    ep.story = story(2)
    for sh in [s for sc in ep.story.scenes for s in sc.shots]:
        sh.qc_score = 4
    storage.save(ep)
    metrics.step("keyframes", ep.id, model="ckpt", seconds=10, item="s01")
    s = client.get("/api/analytics/summary").json()
    assert s["projects"][0]["title"] == "Moon Bride — EP 2"
    assert next(q for q in s["qc"] if q["score"] == 4)["count"] == 2  # from the project file


def test_compare_backfill(client):
    p = storage.create(ProjectCreate(premise="x"))
    cmp = storage.project_dir(p.id) / "compare"
    cmp.mkdir()
    (cmp / "results.json").write_text(json.dumps({
        "wan5b": {"s05": {"seed": 1, "frames": 73, "fps": 24, "seconds": 266.2},
                  "s06": {"seed": 1, "frames": 73, "fps": 24, "seconds": 233.8}},
        "ltx23": {"s05": {"error": "OOM", "seconds": 12.0}},
    }))
    before = (cmp / "results.json").read_bytes()
    s = client.get("/api/analytics/summary").json()
    wan = next(m for m in s["by_model"] if m["model"] == "wan5b")
    assert wan["stage"] == "clips" and wan["count"] == 2 and wan["avg_s"] == 250
    assert s["projects"][0]["project_id"] == p.id and s["projects"][0]["run_s"] == pytest.approx(512, abs=0.1)
    assert any(e.get("source") == "compare" and e["ok"] is False for e in s["errors"])
    assert (cmp / "results.json").read_bytes() == before  # read-only


def test_inventory(client):
    p = storage.create(ProjectCreate(premise="x", video_mode="ltx23"))
    p.story = story(4)
    shots = [s for sc in p.story.scenes for s in sc.shots]
    shots[0].keyframe, shots[0].clip, shots[0].clip_model, shots[0].qc_score = "keyframes/a.png", "clips/a.mp4", "ltx23", 8
    shots[1].keyframe, shots[1].clip, shots[1].qc_score = "keyframes/b.png", "clips/b.mp4", 6
    storage.save(p)
    out = storage.project_dir(p.id) / "output"
    out.mkdir()
    (out / "1.mp4").write_bytes(b"x" * 1000)
    sr = storage.create_series(SeriesCreate(premise="y"))
    storage.create(ProjectCreate(premise="y"), series_id=sr.id, episode_number=1)
    rows = {r["project_id"]: r for r in client.get("/api/analytics/inventory").json()}
    r = rows[p.id]
    assert r["shots"] == 4 and r["keyframes"] == 2 and r["clips_by_model"] == {"ltx23": 1, "wan5b": 1}
    assert r["outputs"] == 1 and r["qc_avg"] == 7 and r["disk_bytes"] > 1000 and r["voices"] == 0
    assert rows[storage.episode_id(sr.id, 1)]["episode_number"] == 1


def test_models_never_expose_key(client, monkeypatch):
    from app import settings_store
    monkeypatch.setattr(settings_store, "load", lambda: settings_store.Settings(
        mode="server", openai_api_key="sk-secretsecretsecret1234",
        servers=[{"id": "spark", "label": "Spark", "base_url": "http://h:1/v1", "api_key": "srv-secretsecret9999"}],
        roles={"script": {"server": "spark", "model": "Qwen/Qwen3-32B"}}))
    m = client.get("/api/analytics/models")
    assert "sk-secret" not in m.text and "srv-secret" not in m.text
    d = m.json()
    assert d["script"] == {"provider": "Spark", "model": "Qwen/Qwen3-32B"}
    assert {v["key"] for v in d["video"]} >= {"wan5b", "wan14b", "ltx23"}
    assert {i["style"] for i in d["image"]} == {"realistic", "anime"} and "af_heart" in d["tts"]["voices"]


def test_system_never_fails(client, monkeypatch):
    monkeypatch.setattr(config, "COMFY_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(config, "OLLAMA_URL", "http://127.0.0.1:9")
    r = client.get("/api/system")
    assert r.status_code == 200
    d = r.json()
    assert d["comfyui"]["ok"] is False and d["ollama"] == {"ok": False, "loaded": []}
    assert d["disk"]["free_bytes"] > 0 and d["queue"]["queued"] >= 0


def test_logs_tail_filter_redact_and_traversal(client, tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    lines = [f"INFO line {i}" for i in range(5000)]
    lines += ["ERROR key sk-abcdefghijklmnopqrstuvwxyz used", "token=hf_ABCDEFGHIJKLMNOPQRSTU here",
              "Authorization: Bearer abc.def.ghi", "\x1b[32mINFO\x1b[0m colored api_key=XYZ123"]
    (logs / "api.err.log").write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("sk-zzzzzzzzzzzzzzzzzzzzzzzz")

    listing = client.get("/api/logs").json()
    assert [f["name"] for f in listing] == ["api.err.log"] and listing[0]["size"] > 0
    t = client.get("/api/logs/api.err.log", params={"lines": 4}).json()["lines"]
    assert len(t) == 4
    joined = "\n".join(t)
    assert "abcdefghijklmnop" not in joined and "sk-***" in joined
    assert "hf_ABCDEF" not in joined and "Bearer ***" in joined and "XYZ123" not in joined
    assert t[-1] == "INFO colored api_key=***"
    many = client.get("/api/logs/api.err.log", params={"lines": 99999}).json()["lines"]
    assert len(many) == 2000 and many[-1] == t[-1]
    q = client.get("/api/logs/api.err.log", params={"lines": 3, "q": "line 49"}).json()["lines"]
    assert q == ["INFO line 4997", "INFO line 4998", "INFO line 4999"]
    q = client.get("/api/logs/api.err.log", params={"q": "LINE 12"}).json()["lines"]
    assert q[0] == "INFO line 12" and len(q) == 111  # 12, 120-129, 1200-1299

    for bad in ("..%2Fsecret.txt", "secret.txt", "..%5Csecret.txt", "%2E%2E%2Fsecret.txt"):
        r = client.get(f"/api/logs/{bad}")
        assert r.status_code == 404 and "zzzz" not in r.text
