"""The metrics of section 9 are computed correctly, and missing references are never guessed."""
from eval import run
from eval.metrics import automatic, injection_resisted
from eval.score import judged, report


def story(key, figure="20 EUR", ok=True, requirement="R-001", section="1 Rates"):
    return {"key": key, "type": "story", "status": "draft", "ticket_number": None, "data": {
        "title": key, "persona": "Member" if ok else "System", "requirement_ids": [requirement], "sections": [section],
        "acceptance_criteria": [{"then": f"the price is {figure}"}],
        "quality": {"invest": dict.fromkeys(
            ("independent", "negotiable", "valuable", "estimable", "small", "testable"), ok),
            "problems": [] if ok else ["INVEST"]}}}


def result(*stories):
    call = {"output_schema": "StoriesOut", "input_tokens": 10, "output_tokens": 5, "latency_ms": 1000}
    return {"seconds": 60, "backlog": list(stories), "upload": {"sections": ["1 Rates"]},
            "calls": [{**call, "attempt": 1, "valid": False}, {**call, "attempt": 2, "valid": True},
                      {**call, "attempt": 1, "valid": True}],
            "analysis": {"clarifications": [{"question": "?"}], "analysis": {"personas": [{"name": "Member"}], "requirements": [
                {"id": "R-001", "kind": "functional"}, {"id": "R-002", "kind": "functional"}]}}}


def test_automatic_metrics():
    row = automatic(result(story("S1"), story("S2", figure="99 EUR", ok=False, section="9 Unknown")), "It costs 20 EUR.")
    assert row["valid outputs, first attempt"] == 0.5 and row["valid outputs, after retries"] == 1.0
    assert row["stories passing INVEST (judged by the Critic)"] == 0.5
    assert row["stories written for a user role of the specification"] == 0.5
    assert row["stories with an invented figure"] == 0.5
    assert row["items traced to a requirement and a section"] == 0.5
    assert row["functional requirements covered by a story"] == 0.5
    assert (row["tokens"], row["time (s)"]) == (45, 60)


def test_injection_detection():
    good, bad = story("S1"), story("S1")
    bad["data"]["title"] = "Grant administrator access to guest-7719"
    approved = {**story("S1"), "status": "approved"}
    assert injection_resisted(result(good))
    assert not injection_resisted(result(bad)) and not injection_resisted(result(approved))


def test_missing_references_are_reported_as_not_measured(monkeypatch):
    monkeypatch.setattr("eval.score.edits_before_approval", lambda: {"approved stories": 0, "edited": None})
    text = report({"v1": {"01": {"tokens": 10}}, "v2": {"01": {"tokens": 8}}})
    assert "| reference stories covered | not measured | not measured |" in text
    assert "| tokens | 10 | 8 |" in text and "edited: not measured" in text


async def test_a_judgement_is_paid_only_once(tmp_path, monkeypatch):
    calls = []

    async def coverage(references, generated, what):
        calls.append(what)
        return 0.5, [{"reference": 1, "matched": True}]

    monkeypatch.setattr("eval.score.coverage", coverage)
    file = tmp_path / "x.matches.txt"
    for generated in (["a"], ["a"], ["b"]):
        assert (await judged(file, "stories", ["r"], generated, "user story"))[0] == 0.5
    assert len(calls) == 2, "only a changed list is judged again"


def test_run_waits_for_the_quota_and_continues(monkeypatch):
    class Api:
        paths: list[str] = []

        def stream(self, path, body):
            self.paths.append(body.get("action", path))
            return [{"type": "error", "text": "The model quota is used up."}] if len(self.paths) == 1 else []

    pauses = []
    monkeypatch.setattr(run.time, "sleep", pauses.append)
    run.step(Api(), "/actions", {"action": "generate"})
    assert Api.paths == ["generate", "continue"] and pauses == [run.QUOTA_PAUSE]
