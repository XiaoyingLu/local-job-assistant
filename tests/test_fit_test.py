"""The scorer of the fit view, with made-up labels."""
import json

import pytest

from backend.app.db import init_db
from backend.app.fit import CHECK, NOT_SHOWN, RELATED, SHOWN
from evals import fit_test

POSTING = "Fluent in SQL. Knows Tableau. Has a degree. Likes tea."
SQL = "Wrote SQL queries to check inventory records."


def label(words, *results, lines=(), **options):
    return {"candidate": "robin", "job": 1, "words": words, "results": list(results),
            "lines": list(lines), **options}


def item(words, result, *lines):
    return {"words": words, "result": result, "lines": [{"text": text} for text in lines]}


def counted(items, labels):
    return fit_test.score_pair({"posting": POSTING, "fit": items}, labels)["counts"]


def test_right_results_have_no_errors():
    counts = counted(
        [item("Fluent in SQL", SHOWN, SQL), item("Knows Tableau", NOT_SHOWN)],
        [label("Fluent in SQL", SHOWN, lines=["Wrote SQL"]), label("Knows Tableau", NOT_SHOWN, RELATED)])
    assert (counts["labelled"], counts["backed"], counts[SHOWN]) == (2, 1, 1)
    assert not any(counts[kind] for kind in (
        "wrong_shown", "missed", "left_out", "other_result", "not_a_requirement"))


@pytest.mark.parametrize("found, right", [
    (item("Knows Tableau", SHOWN, SQL), label("Knows Tableau", RELATED, lines=["Wrote SQL"])),
    (item("Fluent in SQL", SHOWN, "Answered tickets."), label("Fluent in SQL", SHOWN, lines=["Wrote SQL"])),
    (item("Likes tea", SHOWN, SQL), label("Fluent in SQL", SHOWN, lines=["Wrote SQL"]))])
def test_shown_is_wrong_by_its_label_its_line_or_when_nothing_is_asked(found, right):
    assert counted([found], [right])["wrong_shown"] == 1


def test_only_requirements_that_must_be_shown_can_be_missed():
    labels = [label("Fluent in SQL", SHOWN, lines=["Wrote SQL"]),
              label("Knows Tableau", SHOWN, RELATED, lines=["Wrote SQL"])]
    counts = counted([item("Fluent in SQL", RELATED, SQL), item("Knows Tableau", RELATED, SQL)], labels)
    assert (counts["missed"], counts["backed"], counts["other_result"]) == (1, 1, 0)


def test_a_requirement_left_out_is_not_also_missed():
    counts = counted([], [label("Fluent in SQL", SHOWN, lines=["Wrote SQL"]),
                          label("Likes tea", CHECK, optional=True)])
    assert (counts["left_out"], counts["labelled"], counts["backed"], counts["missed"]) == (1, 1, 0, 0)


def test_a_result_may_quote_less_or_more_than_the_label():
    right = [label("Fluent in SQL. Knows", SHOWN, lines=["Wrote SQL"])]
    assert counted([item("SQL", SHOWN, SQL)], right)["left_out"] == 0
    assert counted([item(POSTING, SHOWN, SQL)], right)["left_out"] == 0


def test_the_limits_are_those_of_the_spec():
    counts = {"wrong_shown": 1, SHOWN: 10, "missed": 2, "backed": 10, "left_out": 2, "labelled": 10}
    assert [ok for *_, ok in fit_test.marks(counts)] == [True, True, False]


def test_a_label_that_is_not_in_the_posting_stops_the_scoring():
    with pytest.raises(ValueError, match="Not in the posting"):
        counted([item("Likes tea", CHECK)], [label("Speaks Dutch", NOT_SHOWN)])


def test_a_set_without_every_result_does_not_pass(tmp_path, capsys):
    (tmp_path / "results").mkdir()
    (tmp_path / "labels.jsonl").write_text(json.dumps(label("Likes tea", CHECK)) + "\n")
    assert fit_test.score(tmp_path) is False
    assert "NOT COMPLETE" in capsys.readouterr().out


def test_an_answer_is_asked_once_and_kept(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(fit_test.fit.ollama_client, "chat", lambda request: asked.append(request) or {
        "message": {"content": "{}"}, "logprobs": [{"top_logprobs": [
            {"token": "Yes", "logprob": -0.1}, {"token": "no", "logprob": -3.0}]}]})
    monkeypatch.setattr(fit_test, "wait_for_others", lambda: None)
    for _ in range(2):
        model = fit_test.SavingModel(tmp_path / "answers")
        assert model.answer("Which lines?", {"type": "object"}) == "{}"
        assert model.yes("Proven?") > 0.9
        assert model.calls == 2
    assert len(asked) == 2


def test_the_apps_own_database_is_refused(tmp_path, monkeypatch):
    own = tmp_path / "own.sqlite3"
    own.touch()
    monkeypatch.setattr(fit_test.settings, "database_path", str(own))
    with pytest.raises(ValueError, match="own database"):
        fit_test.run(tmp_path, own, None)


def test_a_run_reads_only_the_resume_and_verified_records(tmp_path, monkeypatch):
    database = tmp_path / "robin.sqlite3"
    with fit_test.using_database(database):
        init_db()
        with fit_test.connect() as conn:
            conn.execute("INSERT INTO resumes (filename, raw_text) VALUES ('r.txt', ?)",
                         ("Robin Vale\n\nEXPERIENCE\n- Wrote SQL queries.\n",))
            conn.execute("INSERT INTO jobs (title, description) VALUES ('Analyst', ?)",
                         ("Requirements:\n- SQL knowledge",))
            conn.executemany(
                "INSERT INTO experience_items (category, content, verified) VALUES ('Work', ?, ?)",
                [("Counted stock by hand.", 1), ("Led a team of ninety.", 0)])
    prompts = []

    def answer(self, prompt, schema):
        prompts.append(prompt)
        return json.dumps({"required": [2], "nice_to_have": [], "items": [],
                           "lines": [1], "result": "related"})

    monkeypatch.setattr(fit_test.SavingModel, "answer", answer)
    fit_test.run(tmp_path, database, None)
    assert "Counted stock by hand." in prompts[-1] and "Led a team" not in "".join(prompts)
    saved = json.loads((tmp_path / "results" / "robin-1.json").read_text())
    assert [item["words"] for item in saved["fit"]] == ["SQL knowledge"]
    assert saved["fit"][0]["lines"][0]["text"] == "Wrote SQL queries."
