"""The local-AI guard and the scrubber. No model server is contacted."""

from __future__ import annotations

import pytest

from datafactory import localai
from datafactory.config import Config


def cfg(tmp_path, **local_ai):
    return Config(home=tmp_path, data={"local_ai": local_ai} if local_ai else {})


def test_loopback_is_allowed_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("FACTORY_LOCAL_AI_URL", raising=False)
    assert localai.settings(cfg(tmp_path))["base_url"] == localai.DEFAULT_URL


def test_other_hosts_are_refused(tmp_path, monkeypatch):
    monkeypatch.delenv("FACTORY_LOCAL_AI_TRUSTED_HOSTS", raising=False)
    monkeypatch.setenv("FACTORY_LOCAL_AI_URL", "https://api.example.com/v1")
    with pytest.raises(localai.LocalAIError, match="only a model on this machine"):
        localai.settings(cfg(tmp_path))


def test_trusted_host_must_resolve_to_a_private_address(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_LOCAL_AI_URL", "http://chat:8000/v1")
    monkeypatch.setenv("FACTORY_LOCAL_AI_TRUSTED_HOSTS", "chat")
    monkeypatch.setattr(localai.socket, "gethostbyname", lambda host: "172.18.0.5")
    assert localai.settings(cfg(tmp_path))["base_url"] == "http://chat:8000/v1"
    monkeypatch.setattr(localai.socket, "gethostbyname", lambda host: "93.184.216.34")
    with pytest.raises(localai.LocalAIError):
        localai.settings(cfg(tmp_path))


def test_scrub_removes_names_numbers_and_emails():
    class FakeCon:
        def execute(self, sql):
            return self

        def fetchall(self):
            return [("Kelly Example",), ("Jesse Example",)]

    text = "Kelly asked jesse to call +1 (202) 555-0177 or mail kelly@example.com about 3 printers."
    out = localai.scrub(text, FakeCon())
    assert "Kelly" not in out and "jesse" not in out.lower()
    assert "555" not in out and "example.com" not in out
    assert "3 printers" in out


def test_owner_notes_are_saved_and_reach_the_local_model(tmp_path, monkeypatch):
    from datafactory.cli import main

    home = tmp_path / "home"
    main(["--home", str(home), "init"])
    main(["--home", str(home), "note", "add", "The number ending 0190 is   the Example Supply Co front desk."])
    main(["--home", str(home), "note", "add", "to be removed"])
    main(["--home", str(home), "note", "remove", "2"])
    config = Config.load(home)
    assert localai.owner_notes(config) == ["The number ending 0190 is the Example Supply Co front desk."]

    class FakeCon:
        def close(self):
            pass

    seen = {}
    monkeypatch.setattr(localai, "gather", lambda *a, **k: ("[2026-03-02 16:00] call (out, 125 s)", 1))
    monkeypatch.setattr(localai, "chat", lambda cfg, messages, **k: seen.update(system=messages[0]["content"]) or "ok")
    assert localai.answer(config, FakeCon(), "Who did I call?")["answer"] == "ok"
    assert "front desk" in seen["system"] and "owner's own notes" in seen["system"]


def test_a_reply_is_checked_against_the_shape_and_sent_back_once(tmp_path, monkeypatch):
    schema = {"type": "object", "required": ["stage"],
              "properties": {"stage": {"type": "string", "enum": ["asked", "done"]}}}
    replies, seen = iter(['Sure! {"stage": "finished"}', '{"stage": "done"}']), []

    def chat(cfg, messages, **k):
        seen.append(messages)
        return next(replies)

    monkeypatch.setattr(localai, "chat", chat)
    usage = {}
    assert localai.chat_json(Config.load(tmp_path), [{"role": "user", "content": "q"}], schema, usage=usage) == {"stage": "done"}
    assert "JSON Schema" in seen[0][-1]["content"]  # the shape is in the prompt, not left to the server
    assert "must be one of: asked, done" in seen[1][-1]["content"] and usage["repairs"] == 1


def test_the_exam_passes_a_perfect_reader_and_fails_a_careless_one(tmp_path, monkeypatch):
    from datafactory import exam

    def event(stage, where="unknown", category="other IT work", cite="E1"):
        return {"what": "x", "category": category, "stage": stage, "where": where, "evidence": [cite],
                "observed": "", "inferred": "", "confidence": "high"}

    def careless(cfg, messages, schema, **k):  # everything is a finished visit, citing a line that is not there
        return {"day_summary": "", "work_related": True, "events": [event("done_onsite", "client_site", cite="E999")]}

    monkeypatch.setattr(localai, "model_name", lambda cfg, endpoint=None: "test-model")
    monkeypatch.setattr(localai, "chat_json", careless)
    assert exam.sit(Config.load(tmp_path))["passed"] == 0

    key = {q["day"]["date"]: q["expect"] for q in exam._days()}

    def perfect(cfg, messages, schema, **k):
        date = messages[-1]["content"].split("\n")[0].split()[-1]
        want = key[date]
        if not want.get("work") and "stage" not in want:
            return {"day_summary": "", "work_related": False, "events": []}
        stage = sorted(want.get("stage") or ["done_remote"])[0]
        return {"day_summary": "", "work_related": True, "events": [event(
            stage, sorted(want.get("where") or ["unknown"])[0], sorted(want.get("category") or ["other IT work"])[0],
            sorted(want.get("cite") or ["E1"])[0])]}

    monkeypatch.setattr(localai, "chat_json", perfect)
    result = exam.sit(Config.load(tmp_path))
    assert result["passed"] == result["days"] == 17, [a for a in result["answers"] if a["wrong"]]
