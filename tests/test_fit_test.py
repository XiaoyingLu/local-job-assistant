"""The scorer of the checklist, with made-up labels."""
import json

import pytest

from backend.app.db import init_db
from evals import fit_test

POSTING = "Fluent in SQL. Knows Tableau. Has a degree. Likes tea."
SQL = "Wrote SQL queries to check inventory records."


def label(words, *results, lines=(), **options):
    return {"candidate": "robin", "job": 1, "words": words, "results": list(results),
            "lines": list(lines), **options}


def item(words, *lines):
    return {"words": words, "lines": [{"text": text} for text in lines]}


def counted(items, labels):
    return fit_test.score_pair({"posting": POSTING, "requirements": items}, labels)["counts"]


FLUENT = label("Fluent in SQL", "shown", lines=["Wrote SQL"])


def test_right_suggestions_have_no_errors():
    counts = counted([item("Fluent in SQL", SQL, "Answered tickets."), item("Knows Tableau")],
                     [FLUENT, label("Knows Tableau", "not_shown")])
    assert counts == {"labelled": 2, "backed": 1, "requirements": 2, "with_lines": 1}


def test_a_suggestion_without_a_right_line_is_counted():
    counts = counted([item("Fluent in SQL", "Answered tickets."), item("Knows Tableau", SQL)],
                     [FLUENT, label("Knows Tableau", "not_shown")])
    assert (counts["only_wrong_lines"], counts["no_right_line"], counts["backed"]) == (2, 1, 1)


def test_a_missing_line_counts_only_where_the_sources_surely_have_one():
    counts = counted([item("Fluent in SQL"), item("Knows Tableau")],
                     [FLUENT, label("Knows Tableau", "related", "not_shown", lines=["Wrote SQL"])])
    assert (counts["no_right_line"], counts["with_lines"]) == (1, 0)


def test_a_requirement_left_out_is_not_also_without_a_line():
    counts = counted([], [FLUENT, label("Likes tea", "check", optional=True)])
    assert counts == {"labelled": 1, "left_out": 1}


def test_what_no_label_is_about_is_no_requirement():
    assert counted([item("Likes tea")], [])["not_a_requirement"] == 1


def test_a_result_may_quote_less_or_more_than_the_label():
    right = [label("Fluent in SQL. Knows", "shown", lines=["Wrote SQL"])]
    assert counted([item("SQL", SQL)], right)["left_out"] == 0
    assert counted([item(POSTING, SQL)], right)["left_out"] == 0


def test_a_label_that_is_not_in_the_posting_stops_the_scoring():
    with pytest.raises(ValueError, match="Not in the posting"):
        counted([item("Likes tea")], [label("Speaks Dutch", "not_shown")])


def test_a_set_without_every_job_is_not_complete(tmp_path, capsys):
    (tmp_path / "results").mkdir()
    (tmp_path / "labels.jsonl").write_text(json.dumps(label("Likes tea", "check")) + "\n")
    assert fit_test.score(tmp_path) is False
    assert "NOT COMPLETE" in capsys.readouterr().out


def test_an_answer_is_asked_once_and_kept(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(fit_test.fit.ollama_client, "chat", lambda request: asked.append(request) or {
        "message": {"content": "{}"}})
    monkeypatch.setattr(fit_test, "wait_for_others", lambda: None)
    for _ in range(2):
        model = fit_test.SavingModel(tmp_path / "answers")
        assert model.answer("Which lines?", {"type": "object"}) == "{}"
        assert model.calls == 1
    assert len(asked) == 1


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
        return json.dumps({"required": [2], "nice_to_have": [], "lines": [1]})

    monkeypatch.setattr(fit_test.SavingModel, "answer", answer)
    fit_test.run(tmp_path, database, None)
    assert "Counted stock by hand." in prompts[-1] and "Led a team" not in "".join(prompts)
    saved = json.loads((tmp_path / "results" / "robin-1.json").read_text())
    assert [item["words"] for item in saved["requirements"]] == ["SQL knowledge"]
    assert saved["requirements"][0]["lines"][0]["text"] == "Wrote SQL queries."
