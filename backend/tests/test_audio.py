"""Voices (voice sheets, cloning, Higgs tags), music and Foley."""
import json

import httpx
import numpy as np
import pytest
import soundfile as sf

from app import audio_engine, config, server_media, settings_store, storage, workflows
from app.pipeline import assemble, sound, voice, voice_sheets
from app.settings_store import ServerUpdate, SettingsUpdate
from tests.test_scene_clips import project_with_media
from tests.test_series import FakeComfy


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(settings_store, "SETTINGS_PATH", tmp_path / "settings.json")


def wav_bytes(seconds=0.5) -> bytes:
    import io
    buf = io.BytesIO()
    sf.write(buf, np.zeros(int(24000 * seconds), "float32"), 24000, format="WAV")
    return buf.getvalue()


def fake_engine(monkeypatch, installed=(audio_engine.DESIGN, audio_engine.CLONE)):
    calls = []

    async def models():
        return ["kokoro", *installed]

    async def speech(dest, text, model, **kw):
        calls.append((model, text, kw))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(wav_bytes())
        return 0.5

    async def noop(*a, **k):
        pass
    monkeypatch.setattr(audio_engine, "models", models)
    monkeypatch.setattr(audio_engine, "speech", speech)
    from app import ollama_client
    monkeypatch.setattr(ollama_client, "free_comfy", noop)
    monkeypatch.setattr(ollama_client.Ollama, "unload", noop)
    return calls


async def test_qwen3_designs_each_speaker_once_and_clones_every_line(monkeypatch):
    calls = fake_engine(monkeypatch)
    settings_store.update(SettingsUpdate(mode="claude"))
    p = project_with_media("wan5b", shots=3)
    lines = sum(len(sh.dialogue) for sc in p.story.scenes for sh in sc.shots)
    await voice.generate_voices(p)
    p = storage.load(p.id)
    designed = [c for c in calls if c[0] == audio_engine.DESIGN]
    cloned = [c for c in calls if c[0] == audio_engine.CLONE]
    speakers = {ln.character_id for sc in p.story.scenes for sh in sc.shots for ln in sh.dialogue}
    assert len(designed) == len(speakers & {c.id for c in p.story.characters})
    assert designed[0][1] == voice_sheets.SAMPLE_TEXT and "voice" in designed[0][2]["instructions"].lower()
    assert len(cloned) == lines and all(c[2]["ref"].is_file() and c[2]["ref_text"] for c in cloned)
    c1 = next(c for c in p.story.characters if c.id in speakers)
    assert c1.voice_sample.startswith(f"characters/{c1.id}_voice_") and c1.voice_text == voice_sheets.SAMPLE_TEXT
    # a second run keeps the designed voices
    calls.clear()
    await voice.generate_voices(storage.load(p.id))
    assert not [c for c in calls if c[0] == audio_engine.DESIGN]


async def test_kokoro_setting_or_missing_engine_uses_named_voices(monkeypatch):
    calls = fake_engine(monkeypatch, installed=())
    monkeypatch.setattr(voice, "_kokoro_installed", lambda: False)  # installed app: Kokoro in the engine
    settings_store.update(SettingsUpdate(mode="claude"))
    p = project_with_media("wan5b", shots=1)
    await voice.generate_voices(p)
    assert calls and all(c[0] == "kokoro" and c[2]["voice"] for c in calls)


def test_higgs_tags_from_free_text_emotions():
    assert server_media.higgs_tags("cold contempt") == "<|emotion:anger|>"
    assert server_media.higgs_tags("tearful, whispering") == "<|emotion:sadness|><|style:whispering|>"
    assert server_media.higgs_tags("neutral") == ""
    assert server_media.clones("bosonai/higgs-tts-3-4b") and server_media.clones("Qwen/Qwen3-TTS-12Hz-1.7B-Base")
    assert not server_media.clones("Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice")


async def test_server_clone_request_carries_the_sample_and_tags(monkeypatch, tmp_path):
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, content=wav_bytes())
    real = httpx.AsyncClient
    monkeypatch.setattr(server_media.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    settings_store.update(SettingsUpdate(mode="server", servers=[ServerUpdate(label="Spark", base_url="h:8000",
                                                                              extra_urls=["h:8001"])]))
    s = settings_store.load()
    s.servers[0].model_urls = {"bosonai/higgs-tts-3-4b": "http://h:8001/v1"}
    s.roles = {"tts": settings_store.RoleRef(server="spark", model="bosonai/higgs-tts-3-4b")}
    settings_store.save(s)
    ref = tmp_path / "ref.wav"
    ref.write_bytes(wav_bytes())
    secs = await server_media.speech("Get out.", "", tmp_path / "o.wav", ref=ref, ref_text="sample words",
                                     emotion="furious", instructions="Speak furious.")
    b = bodies[0]
    assert secs == 0.5 and b["input"] == "<|emotion:anger|>Get out." and b["ref_text"] == "sample words"
    assert b["ref_audio"].startswith("data:audio/wav;base64,") and "voice" not in b and "instructions" not in b


def test_music_and_foley_workflows():
    w = workflows.ace_music("dark score", 45.0, 7, "p")
    enc = next(n["inputs"] for n in w.values() if n["class_type"] == "TextEncodeAceStepAudio1.5")
    assert enc["duration"] == 45.0 and enc["lyrics"] == "[Instrumental]"
    ks = next(n["inputs"] for n in w.values() if n["class_type"] == "KSampler")
    assert (ks["steps"], ks["cfg"]) == (8, 1.0)
    f = workflows.foley("clip.mp4", "door slams", 3.5, 9, "p")
    samp = next(n["inputs"] for n in f.values() if n["class_type"] == "HunyuanFoleySampler")
    assert samp["duration"] == 3.5 and "speech" in samp["negative_prompt"] and samp["image"][1] == 0


async def test_score_and_foley_are_rendered_and_mixed(monkeypatch):
    settings_store.update(SettingsUpdate(mode="claude"))

    async def noop(*a, **k):
        pass
    from app import llm
    monkeypatch.setattr(llm, "free_local", noop)
    p = project_with_media("wan5b", shots=2)
    pdir = storage.project_dir(p.id)
    fake = FakeComfy()
    rel = await sound.generate_music(p, comfy=fake)
    assert rel.startswith(sound.AUTO_PREFIX) and storage.load(p.id).music == rel
    p = storage.load(p.id)
    p.music = "music/mine.mp3"  # the user's own track is never replaced
    assert await sound.generate_music(p, comfy=fake, force=True) is None
    sh = p.story.scenes[0].shots[0]
    sh.clip = "clips/c.mp4"
    (pdir / "clips").mkdir(exist_ok=True)
    assemble.run([assemble.find_tool("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=96x160:d=1",
                  pdir / "clips" / "c.mp4"])
    storage.save(p)
    assert await sound.generate_foley(p, comfy=fake) == 1
    assert storage.load(p.id).story.scenes[0].shots[0].sfx.startswith(f"sfx/{sh.id}_")


def test_mix_puts_foley_under_the_dialogue(tmp_path):
    sfx = tmp_path / "s.wav"
    sf.write(sfx, np.full(24000 * 2, 0.5, "float32"), 24000)
    dest = tmp_path / "mix.m4a"
    assemble.mix_audio([], 3.0, tmp_path, None, dest, sfx=[(1.0, 1.5, sfx)])
    assert dest.is_file() and 2.9 < assemble.media_duration(dest) < 3.2


async def test_clip_with_its_own_sound_skips_foley_and_is_mixed(monkeypatch):
    """LTX-2.3 clips carry ambience: no Foley for them, and assembly lays their audio under the dialogue."""
    settings_store.update(SettingsUpdate(mode="claude"))

    async def noop(*a, **k):
        pass
    from app import llm
    monkeypatch.setattr(llm, "free_local", noop)
    p = project_with_media("ltx23", shots=2)
    pdir = storage.project_dir(p.id)
    (pdir / "clips").mkdir(exist_ok=True)
    ff = assemble.find_tool("ffmpeg")
    assemble.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=96x160:d=2", "-f", "lavfi",
                  "-i", "sine=frequency=300:duration=2", "-shortest", pdir / "clips" / "loud.mp4"])
    assemble.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=96x160:d=2", pdir / "clips" / "mute.mp4"])
    shots = [sh for sc in p.story.scenes for sh in sc.shots]
    shots[0].clip, shots[1].clip = "clips/loud.mp4", "clips/mute.mp4"
    storage.save(p)
    assert assemble.has_audio(pdir / "clips" / "loud.mp4") and not assemble.has_audio(pdir / "clips" / "mute.mp4")
    fake = FakeComfy()
    assert await sound.generate_foley(storage.load(p.id), comfy=fake) == 1  # only the silent clip
    mixed = {}
    real_mix = assemble.mix_audio

    def spy(events, total, pdir_, music, dest, sfx=None):
        mixed["sfx"] = sfx
        return real_mix(events, total, pdir_, music, dest, sfx=sfx)
    monkeypatch.setattr(assemble, "mix_audio", spy)
    p = storage.load(p.id)
    p.music = None
    for sc in p.story.scenes:  # the fake Foley file isn't audio
        for sh in sc.shots:
            sh.sfx = None
    storage.save(p)
    await assemble.assemble(p)
    names = [path.name for _, _, path in mixed["sfx"]]
    assert any(n.startswith(f"amb_{shots[0].id}") for n in names)
