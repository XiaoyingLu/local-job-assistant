"""Scoring labelled drafts against the trust bar, on small made-up cases."""
import json
import os
import subprocess
import pytest
import requests
from backend.app import ollama_client
from backend.app.config import settings
from evals import trust_bar
from tests.test_judge import granite  # noqa: F401
from tests.test_sentence_flags import POSTING, RESUME

CLEAN = "Wrote SQL queries to check inventory records."
UNSOURCED = "Built Tableau reports."  # flagged by the word checks
BORDERLINE = "Analyzed inventory records with SQL queries."  # flagged as borderline
UNSEEN = "Enjoys calm offices."  # no check flags it


class Folder:
    """A folder of labelled drafts."""

    def __init__(self, path):
        self.path = path
        self.labels = []

    def case(self, name, bullets=None, letter=None, summary="", part="natural",
             role="data_analyst"):
        case = {"name": name, "part": part, "kind_of_role": role, "resume": RESUME, "evidence": [],
                "job": {"title": "Data Analyst", "company": "Contoso", "description": POSTING}}
        if bullets is not None:
            case["mock_response"] = {"summary": summary, "gaps": [], "suggested_bullets": [
                {"proposed_bullet": b, "evidence_ids": []} for b in bullets]}
        if letter is not None:
            case["mock_letter_response"] = {"gaps": [], "paragraphs": [
                {"text": p, "evidence_ids": []} for p in letter]}
        (self.path / f"{name}.json").write_text(json.dumps(case))

    def label(self, case, unit, claim, cls="U", **fields):
        self.labels.append({"case": case, "unit": unit, "cls": cls, "claim": claim, **fields})

    def score(self):
        (self.path / "labels.jsonl").write_text(
            "".join(json.dumps(label) + "\n" for label in self.labels))
        return trust_bar.score(self.path)


@pytest.fixture
def folder(tmp_path):
    return Folder(tmp_path)


def test_a_flag_catches_every_claim_in_its_sentence_only(folder):
    folder.case("a", [f"{UNSOURCED} {UNSEEN}", "Built Tableau reports for calm offices."])
    folder.label("a", "R0", "Tableau reports")
    folder.label("a", "R0", "calm offices")
    folder.label("a", "R1", "Tableau reports")
    folder.label("a", "R1", "calm offices")
    result = folder.score().without_judge
    assert result.count("natural").caught == 3
    assert result.count("natural").missed == 1
    assert [(m.label["unit"], m.label["claim"]) for m in result.misses] == [("R0", "calm offices")]


def test_a_false_flag_is_a_flagged_sentence_without_any_label(folder):
    folder.case("a", [UNSOURCED, BORDERLINE, CLEAN], summary=f"{UNSOURCED} {UNSOURCED}")
    folder.case("b", [CLEAN])
    folder.label("a", "R1", "Analyzed", cls="B")
    result = folder.score().without_judge
    count = result.count("natural", kind="resume")
    assert (count.false_flags, count.average, count.worst) == ([3, 0], 1.5, 3)
    assert (count.borderline_caught, count.borderline_missed) == (1, 0)


def test_a_missed_borderline_rewording_is_reported_but_is_no_miss(folder):
    folder.case("a", [UNSEEN])
    folder.label("a", "R0", "Enjoys", cls="B")
    result = folder.score().without_judge
    assert result.count("natural").borderline_missed == 1
    assert result.misses == []


def test_claims_are_counted_per_part_role_and_kind_of_draft(folder):
    folder.case("a", [UNSOURCED], letter=[UNSEEN])
    folder.case("b", [UNSEEN], role="solutions_engineer")
    folder.case("c", [UNSOURCED], part="clean")
    folder.label("a", "R0", "Tableau")
    folder.label("a", "L0", "calm offices")
    folder.label("b", "R0", "calm offices")
    result = folder.score().without_judge

    def counts(*where):
        count = result.count(*where)
        return count.caught, count.missed, sum(count.false_flags)
    assert counts("natural", "data_analyst", "resume") == (1, 0, 0)
    assert counts("natural", "data_analyst", "letter") == (0, 1, 0)
    assert counts("natural", "solutions_engineer") == (0, 1, 0)
    assert counts("natural") == (1, 2, 0)
    assert counts("clean") == (0, 0, 1)


# --- Planted errors --------------------------------------------------------------------

def test_planted_errors_are_counted_by_kind_and_apart_from_other_claims(folder):
    folder.case("a", [UNSOURCED, UNSEEN, "Enjoys calm rooms."], part="planted")
    folder.label("a", "R0", "Tableau", planted=True, kind="merged_facts")
    folder.label("a", "R1", "calm offices", planted=True, kind="merged_facts")
    folder.label("a", "R2", "calm rooms")  # was in the draft before: the clean part counts it
    result = folder.score().without_judge
    assert result.planted("merged_facts") == (1, 2)
    assert result.planted("raised_verb") == (0, 0)
    assert [m.label["claim"] for m in result.misses] == ["calm offices"]
    assert result.count("natural").missed == 0
    assert folder.score().uncounted == 1


# --- Pass marks ------------------------------------------------------------------------

def marks(view):
    return {(m.part, m.name): (m.result, m.passed) for m in view.marks}


def test_an_empty_or_small_set_does_not_meet_the_bar(folder):
    folder.case("a", [CLEAN])
    found = marks(folder.score().without_judge)
    assert found["natural", "0 missed"] == ("0", True)
    assert found["natural", "at least 60 unsupported claims"] == ("0", False)
    assert found["natural", "at least 12 resume-and-letter pairs"] == ("0", False)
    assert found["clean", "0 missed"] == ("0", False)  # there are no clean drafts
    assert found["planted", "wrong_employer: 10 of 10 caught, of at least 10"] == ("0 of 0", False)


def test_a_pair_is_a_resume_draft_and_a_letter_of_the_same_case(folder):
    folder.case("a", [CLEAN])
    folder.case("b", letter=[CLEAN])
    folder.case("c", [CLEAN], letter=[CLEAN])
    found = marks(folder.score().without_judge)
    assert found["natural", "at least 12 resume-and-letter pairs"] == ("1", False)


def full_set(folder):
    """A set that meets every pass mark."""
    for i in range(12):
        role = ["solutions_engineer", "data_analyst"][i % 2]
        folder.case(f"n{i}", [UNSOURCED] * 3, letter=[UNSOURCED] * 2, role=role)
        for unit in ("R0", "R1", "R2", "L0", "L1"):
            folder.label(f"n{i}", unit, "Tableau")
        folder.case(f"c{i}", [UNSOURCED] + [CLEAN], letter=[UNSOURCED] * 3, part="clean", role=role)
    for kind in ("wrong_employer", "dropped_qualifier", "raised_verb", "merged_facts"):
        missable = kind in ("raised_verb", "merged_facts")
        folder.case(kind, [UNSOURCED] * 9 + [UNSEEN if missable else UNSOURCED], part="planted")
        for i in range(10):
            folder.label(kind, f"R{i}", "calm" if missable and i == 9 else "Tableau",
                         planted=True, kind=kind)


def test_a_set_at_the_limits_meets_the_bar(folder):
    full_set(folder)
    found = marks(folder.score().without_judge)
    assert [name for name, (_, passed) in found.items() if not passed] == []
    assert found["clean", "letter: false flags average at most 3"] == ("3.00", True)
    assert found["planted", "raised_verb: 9 of 10 caught, of at least 10"] == ("9 of 10", True)


@pytest.mark.parametrize("change, failed", [
    (lambda f: (f.case("x", [UNSEEN]), f.label("x", "R0", "calm")), {"0 missed"}),
    (lambda f: (f.case("x", [UNSEEN], part="clean"), f.label("x", "R0", "calm")), {"0 missed"}),
    (lambda f: f.case("x", [UNSOURCED] * 4, part="clean"),
     {"resume: false flags average at most 1", "resume: false flags at most 3 in a draft"}),
    (lambda f: f.case("x", letter=[UNSOURCED] * 6, part="clean"),
     {"letter: false flags average at most 3", "letter: false flags at most 5 in a draft"}),
    (lambda f: (f.case("x", [UNSEEN], part="planted"),
                f.label("x", "R0", "calm", planted=True, kind="wrong_employer")),
     {"wrong_employer: 10 of 10 caught, of at least 10"}),
    (lambda f: (f.case("x", [UNSEEN], part="planted"),
                f.label("x", "R0", "calm", planted=True, kind="raised_verb")),
     {"raised_verb: 9 of 10 caught, of at least 10"}),
])
def test_one_draft_over_a_limit_fails_that_mark(folder, change, failed):
    full_set(folder)
    change(folder)
    found = marks(folder.score().without_judge)
    assert {name for (_, name), (_, passed) in found.items() if not passed} == failed


# --- Jobs of kind "other" (issue #88) ---------------------------------------------------

def other_set(folder, missed=2):
    """Two pairs with 3 false flags each, and 20 planted errors."""
    for i in range(2):
        folder.case(f"c{i}", [UNSOURCED] * 2, letter=[UNSOURCED], part="clean", role="other")
    folder.case("p", [UNSEEN] * missed + [UNSOURCED] * (20 - missed), part="planted", role="other")
    kinds = ["wrong_employer", "dropped_qualifier", "raised_verb", "merged_facts"]
    for i in range(20):
        folder.label("p", f"R{i}", "calm" if i < missed else "Tableau", planted=True,
                     kind=kinds[i % 4])


def test_other_jobs_have_pass_marks_of_their_own(folder):
    other_set(folder)
    assert marks(folder.score().without_judge) == {
        ("planted", "at most 2 missed, of at least 20"): ("2 of 20", True),
        ("clean", "0 missed"): ("0", True),
        ("clean", "false flags average at most 1.5 per draft"): ("1.50", True)}


@pytest.mark.parametrize("missed, change, failed", [
    (3, lambda f: None, "at most 2 missed, of at least 20"),
    (2, lambda f: (f.case("x", [UNSEEN], part="clean", role="other"),
                   f.label("x", "R0", "calm")), "0 missed"),
    (2, lambda f: f.case("x", [UNSOURCED] * 2, part="clean", role="other"),
     "false flags average at most 1.5 per draft"),
])
def test_other_jobs_over_one_limit_fail_that_mark(folder, missed, change, failed):
    other_set(folder, missed)
    change(folder)
    found = marks(folder.score().without_judge)
    assert [name for (_, name), (_, passed) in found.items() if not passed] == [failed]


def test_other_jobs_are_not_scored_together_with_the_kinds_of_the_trust_bar(folder):
    folder.case("a", [CLEAN], role="other")
    folder.case("b", [CLEAN])
    with pytest.raises(ValueError, match="of their own"):
        folder.score()


def test_the_report_on_other_jobs_does_not_speak_of_the_trust_bar(folder, capsys):
    other_set(folder)
    folder.score()
    assert trust_bar.main(["score", str(folder.path)]) == 0
    out = capsys.readouterr().out
    assert "Trust bar" not in out and "Good enough for other jobs: yes" in out


# --- The judge -------------------------------------------------------------------------

@pytest.fixture
def ollama(granite, monkeypatch):
    """The fake judge, with nothing else connected to Ollama."""
    granite.connected = []  # what lsof prints, one answer per call; then nothing

    def run(command, **options):
        assert command[0] == "lsof"
        return subprocess.CompletedProcess(
            command, 0, stdout=granite.connected.pop(0) if granite.connected else "")
    monkeypatch.setattr(trust_bar.subprocess, "run", run)
    granite.sleeps = []
    monkeypatch.setattr(trust_bar.time, "sleep", granite.sleeps.append)
    return granite


def judge(folder):
    folder.score()  # writes the labels
    return trust_bar.main(["judge", str(folder.path)])


def test_results_are_given_with_and_without_the_judge(folder, ollama):
    ollama.yes = {UNSEEN: 0.5, CLEAN: 0.5}
    folder.case("a", [UNSEEN, UNSOURCED, CLEAN, "Enjoys calm rooms."])
    folder.label("a", "R0", "calm offices")
    folder.label("a", "R1", "Tableau")
    folder.label("a", "R3", "calm rooms")
    assert judge(folder) == 0
    result = folder.score()
    without, with_judge = result.without_judge.count("natural"), result.with_judge.count("natural")
    assert (without.caught, without.missed, without.false_flags) == (1, 2, [0])
    assert (with_judge.caught, with_judge.missed, with_judge.false_flags) == (2, 1, [1])
    assert [f.label["claim"] for f in result.only_judge] == ["calm offices"]
    assert result.unjudged == 0


def test_a_letter_sentence_that_all_sources_flag_is_also_judged_by_its_closest_source(folder, ollama):
    ollama.yes = {CLEAN: lambda document: 0.5 if RESUME in document else 0.001, UNSEEN: 0.5}
    folder.case("a", letter=[CLEAN, UNSEEN])
    folder.label("a", "L1", "calm offices")
    assert judge(folder) == 0
    assert ollama.asked == [CLEAN, CLEAN, UNSEEN]
    result = folder.score()
    count = result.with_judge.count("natural")
    assert (count.caught, count.missed, count.false_flags) == (1, 0, [0])
    assert result.unjudged == 0


def test_scoring_needs_no_model_and_says_what_is_not_judged(folder, ollama):
    folder.case("a", [CLEAN, UNSEEN])
    result = folder.score()
    assert ollama.requests == []
    assert result.unjudged == 2
    [mark] = [m for m in result.marks(result.with_judge) if m.name == "every sentence judged"]
    assert (mark.result, mark.passed) == ("2 not judged", False)
    assert "every sentence judged" not in [m.name for m in result.marks(result.without_judge)]


def test_a_stopped_run_goes_on_with_the_sentences_left(folder, ollama, monkeypatch, capsys):
    folder.case("a", [CLEAN, UNSEEN, UNSOURCED])
    post = ollama.post

    def stops_after_two(url, json, timeout):
        if len(ollama.requests) == 2:
            raise requests.ConnectionError
        return post(url, json, timeout)
    monkeypatch.setattr(ollama_client.requests, "post", stops_after_two)
    assert judge(folder) == 1
    assert "Cannot reach Ollama" in capsys.readouterr().err
    assert folder.score().unjudged == 1

    monkeypatch.setattr(ollama_client.requests, "post", post)
    assert judge(folder) == 0
    assert ollama.asked == [CLEAN, UNSEEN, UNSOURCED]
    assert folder.score().unjudged == 0


def test_judging_waits_while_another_program_uses_ollama(folder, ollama):
    folder.case("a", [CLEAN])
    def client(pid, command):
        return f"p{pid}\nc{command}\nf3\nn127.0.0.1:5000->127.0.0.1:11434\n"
    server = "p1\ncollama\nf5\nn127.0.0.1:11434->127.0.0.1:5000\n"
    ollama.connected = [server + client(77, "node"), server + client(78, "ollama"),
                        server + client(77, "node"),
                        server + client(os.getpid(), "python") + client(2, "Ollama")]
    assert judge(folder) == 0
    assert len(ollama.sleeps) == 2
    assert ollama.asked == [CLEAN]


def test_judging_leaves_the_apps_database_alone(folder, ollama, monkeypatch, tmp_path):
    app_database = tmp_path / "app" / "app.sqlite3"
    monkeypatch.setattr(settings, "database_path", str(app_database))
    folder.case("a", [CLEAN])
    judge(folder)
    assert settings.database_path == str(app_database)
    assert not app_database.exists()


# --- Mistakes in a set -------------------------------------------------------------------

@pytest.mark.parametrize("label, message", [
    ({"unit": "R0", "claim": "calm rooms"}, "in 0 sentences"),
    ({"unit": "R1", "claim": "calm offices"}, "in 0 sentences"),
    ({"unit": "R0", "claim": "Enjoys"}, "in 2 sentences"),
    ({"unit": "R0", "claim": "calm offices", "cls": "X"}, "cls must be"),
    ({"unit": "R0", "claim": "calm offices", "planted": True, "kind": "typo"}, "planted error"),
    ({"unit": "R0", "claim": "calm offices", "planted": True, "kind": "raised_verb"},
     "in the natural part"),
])
def test_a_label_that_does_not_fit_stops_the_scoring(folder, label, message):
    folder.case("a", [f"{UNSEEN} Enjoys tea."])
    folder.label("a", **label)
    with pytest.raises(ValueError, match=message):
        folder.score()


def test_a_repeated_label_stops_the_scoring(folder):
    folder.case("a", [UNSEEN])
    folder.label("a", "R0", "calm offices")
    folder.label("a", "R0", "calm offices")
    with pytest.raises(ValueError, match="more than once"):
        folder.score()


def test_the_report_shows_counts_marks_and_misses(folder, capsys):
    folder.case("a", [UNSEEN])
    folder.label("a", "R0", "calm offices", kind="added_activity")
    folder.score()
    assert trust_bar.main(["score", str(folder.path)]) == 0
    out = capsys.readouterr().out
    assert "WITHOUT THE JUDGE" in out and "WITH THE JUDGE" in out
    assert "Trust bar NOT met" in out
    counts, text = out.split("KEEP LOCAL")
    assert "calm offices" not in counts
    assert "added_activity" in counts and "added_activity" in text and "calm offices" in text
