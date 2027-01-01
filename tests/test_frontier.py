import json
import re
import pytest
from backend.app import services
from evals import frontier

RESUME = """Alex Candidate

EXPERIENCE
Analyst, Company A (2020 - Present)
- Wrote SQL queries to check inventory records.
- Helped the finance team test a gift card system.
"""


def case(name, bullet="Wrote SQL queries to check inventory records."):
    return {"name": name, "description": "", "resume": RESUME, "part": "clean",
            "kind_of_role": "data_analyst", "expect": {}, "model": "gemma4:latest",
            "job": {"title": "Data Analyst", "company": "Company B", "description": "Uses SQL."},
            "evidence": [],
            "mock_response": {"summary": "", "keywords_to_consider": [], "gaps": [],
                              "suggested_bullets": [{"proposed_bullet": bullet,
                                                     "evidence_ids": []}]},
            "mock_letter_response": {"paragraphs": [
                {"text": "I wrote SQL queries.", "evidence_ids": []}], "gaps": []}}


@pytest.fixture
def folder(tmp_path):
    for name in frontier.SETS:
        (tmp_path / name).mkdir()
        (tmp_path / name / "robin-1-clean.json").write_text(json.dumps(
            case("robin-1-clean", f"Led the {name} team.")))
    return tmp_path


@pytest.mark.parametrize("counts, expected", [
    ((12, 10, 10), "still useful"), ((12, 9, 0), "do not solve"), ((11, 11, 0), "Inconclusive"),
    ((4, 0, 0), "Inconclusive"), ((3, 3, 0), "rarely need"), ((15, 12, 12), "still useful")])
def test_the_cut_offs(counts, expected):
    assert expected in frontier.conclusion(*counts)
    assert "cost more" not in frontier.conclusion(*counts)


def test_more_false_flags_than_catches_is_part_of_the_conclusion():
    assert "cost more" in frontier.conclusion(12, 12, 13)


def test_an_unreadable_answer_is_asked_for_again_and_a_saved_one_is_not(tmp_path):
    answers = iter(["no json", '```json\n{"a": 1}\n```'])
    assert frontier.saved_answer(tmp_path, "x", "p", json.loads, lambda _: next(answers)) == {"a": 1}
    assert frontier.saved_answer(tmp_path, "x", "p", json.loads, None) == {"a": 1}
    saved, = (tmp_path / "answers").glob("*.json")
    assert json.loads(saved.read_text())["tries"] == 2
    with pytest.raises(RuntimeError, match="no usable answer"):
        frontier.saved_answer(tmp_path, "y", "p", json.loads, lambda _: "no")


def test_labels_must_cover_every_sentence_once():
    read = frontier.read_labels([1, 2])
    good = [{"n": 1, "cls": "S"}, {"n": 2, "cls": "U"}]
    assert set(read(json.dumps({"labels": good}))) == {1, 2}
    for wrong in (good[:1], good + good[:1], [good[0], {"n": 2, "cls": "X"}], [{"n": 1}], "x"):
        with pytest.raises(ValueError):
            read(json.dumps({"labels": wrong}))


def test_a_label_sheet_does_not_tell_the_set_or_the_model(folder):
    sheets = frontier.make_sheets(folder)
    assert sorted(sheet["set"] for sheet in sheets) == sorted(frontier.SETS)
    for sheet in sheets:
        prompt = frontier.label_prompt({**sheet, "sentences": [{"unit": "R0", "text": "Text."}]})
        assert not re.search(r"claude|gemma|frontier|robin|local|\bapp\b", prompt, re.IGNORECASE)
        assert "Unsupported claim: A claim the sources do not back" in prompt


def test_passes_are_compared_and_only_differences_settled(folder):
    asked = []

    def ask(prompt):
        asked.append(prompt)
        if "Two people labelled" in prompt:
            ids = re.findall(r"^id (\S+)$", prompt, re.MULTILINE)
            return json.dumps({"labels": [{"n": i, "cls": "U", "claim": "Led", "why": "w"}
                                          for i in ids]})
        numbers = [int(n) for n in re.findall(r"^(\d+)\. ", prompt, re.MULTILINE)]
        # The passes differ on the "Led" sentence of the plain set alone.
        again = sum(p == prompt for p in asked) > 1
        return json.dumps({"labels": [
            {"n": n, "cls": "U" if again and n == 1 and "Led the plain" in prompt else "S"}
            for n in numbers]})

    frontier.label(folder, ask)
    settling = [p for p in asked if "Two people labelled" in p]
    assert len(asked) == 7 and len(settling) == 1
    assert "Led the plain team." in settling[0] and "Led the app team." not in settling[0]
    found = [json.loads(x) for x in (folder / "plain" / "labels.jsonl").read_text().splitlines()]
    assert [(x["unit"], x["cls"], x["claim"]) for x in found] == [("R0", "U", "Led the plain team.")]
    assert (folder / "app" / "labels.jsonl").read_text() == ""
    with pytest.raises(ValueError, match="frozen"):
        frontier.label(folder, ask)


def test_drafts_are_made_once_and_without_what_the_checks_found(tmp_path, monkeypatch):
    source, folder = tmp_path / "source", tmp_path / "set"
    source.mkdir()
    (source / "robin-1-clean.json").write_text(json.dumps(case("robin-1-clean")))
    calls = []

    def ask(prompt):
        calls.append(prompt)
        if "Please tailor my resume" in prompt:
            return json.dumps({"summary": "Analyst.", "bullets": ["Led SQL."], "letter": ["I led."]})
        if "Choose the source facts" in prompt:
            return '{"facts": [1], "gaps": []}'
        if "middle paragraphs" in prompt:
            return '{"paragraphs": [{"text": "I wrote SQL queries.", "evidence_ids": []}]}'
        return json.dumps({"summary": "Analyst.", "keywords_to_consider": [], "gaps": [],
                           "suggested_bullets": [{"proposed_bullet": "Led SQL.",
                                                  "evidence_ids": []}]})

    monkeypatch.setattr(frontier.saved_answer, "__defaults__", (ask,))
    before = services.generate
    frontier.generate(source, folder)
    frontier.generate(source, folder)
    assert len(calls) == 4 and services.generate is before
    for name in ("plain", "app"):
        made = json.loads((folder / name / "robin-1-clean.json").read_text())
        assert made["model"] == frontier.MODEL
        assert made["mock_response"]["suggested_bullets"][0]["proposed_bullet"] == "Led SQL."
        assert "validation" not in json.dumps(made) and "flags" not in json.dumps(made)
    assert (folder / "local" / "robin-1-clean.json").exists()


def test_citing_adds_the_matching_record_and_changes_no_text_or_label(folder):
    made = case("robin-1-clean", "Compared plant waste by supplier in a pivot table.")
    made["evidence"] = [{
        "id": 7, "category": "Reporting", "company": "Company A", "project": "Waste",
        "role": "Analyst", "start_date": "2024", "end_date": "2024", "skills": [],
        "content": "Compared plant waste by supplier in a pivot table.", "evidence_note": "",
        "verified": True}]
    (folder / "plain" / "robin-1-clean.json").write_text(json.dumps(made))
    (folder / "plain" / "labels.jsonl").write_text("")
    (folder / "plain" / "judge_answers.sqlite3").write_bytes(b"")
    frontier.cite(folder)
    cited = json.loads((folder / frontier.CITED / "robin-1-clean.json").read_text())
    bullet, = cited["mock_response"]["suggested_bullets"]
    assert bullet["evidence_ids"] == [7]
    bullet["evidence_ids"] = []
    cited["mock_letter_response"]["paragraphs"][0]["evidence_ids"] = []
    assert cited == made
