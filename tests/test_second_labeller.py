import json
import pytest
from evals import second_labeller as second
from evals.trust_bar import Draft, Sentence


def sentence(text, *labels, unit="R0"):
    return Sentence(unit, text, False, "not_flagged", list(labels))


def draft(part, *sentences, case="robin-1"):
    return Draft(case, part, "data_analyst", "resume", list(sentences))


def test_an_unsupported_claim_decides_the_label_of_a_sentence():
    assert second.first_label([{"cls": "B"}, {"cls": "U"}]) == "U"
    assert second.first_label([{"cls": "B"}]) == "B"
    assert second.first_label([]) == "S"


def test_planted_reviewed_and_repeated_sentences_are_not_drawn():
    found = second.candidates([
        draft("natural", sentence("Wrote reports."),
              sentence("Led it.", {"cls": "U", "reviewed_by_user": True})),
        draft("clean", sentence("wrote reports")),
        draft("planted", sentence("Ran the company.", {"cls": "U", "planted": True}))])
    assert [(item["text"], item["cls"]) for item in found] == [("Wrote reports.", "S")]
    assert found[0]["passage"] == ["Wrote reports.", "Led it."]


def test_the_sentences_shown_do_not_give_their_label_or_case_away():
    found = [{"case": f"{person}-1-natural", "unit": "R0", "kind": "resume",
              "text": f"{person} {cls} {n}", "passage": [], "cls": cls}
             for person in ("robin", "alex") for cls in "UBS" for n in range(3)]
    shown, key = second.draw(found, {"U": 2, "B": 1, "S": 2}, seed=1)
    assert all(item.keys() == {"id", "person", "kind", "text", "passage"} for item in shown)
    assert [item["person"] for item in shown] == sorted(item["person"] for item in shown)
    assert sorted(label["cls"] for label in key["labels"].values()) == ["B", "S", "S", "U", "U"]
    assert key["drawn_from"] == {"U": 6, "B": 6, "S": 6}
    for item in shown:
        assert item["text"].split()[1] == key["labels"][str(item["id"])]["cls"]


def test_answers_are_saved_one_by_one_and_unknown_ones_refused(tmp_path):
    second.save_answer(tmp_path, {"1", "2"}, {"id": 1, "cls": "U", "note": "why"})
    second.save_answer(tmp_path, {"1", "2"}, {"id": 2, "cls": "S"})
    second.save_answer(tmp_path, {"1", "2"}, {"id": 1, "cls": "B"})
    assert second.load_answers(tmp_path) == {
        "1": {"cls": "B", "note": ""}, "2": {"cls": "S", "note": ""}}
    for wrong in ({"id": 3, "cls": "U"}, {"id": 1, "cls": "X"}):
        with pytest.raises(ValueError):
            second.save_answer(tmp_path, {"1", "2"}, wrong)


def key_of(classes, drawn_from):
    return {"labels": {str(n): {"cls": cls} for n, cls in enumerate(classes)},
            "drawn_from": drawn_from}


def answers_of(classes):
    return {str(n): {"cls": cls, "note": ""} for n, cls in enumerate(classes)}


def test_the_comparison():
    result = second.compare(key_of("UUBS", {"U": 10, "B": 10, "S": 80}), answers_of("USSS"))
    assert (result["same"], result["same_unsupported"], result["size"]) == (2, 3, 4)
    # By chance: U 2*1, S 1*3 of 16, so (0.5 - 5/16) / (1 - 5/16).
    assert result["kappa"] == pytest.approx(3 / 11)
    assert result["kappa_unsupported"] == pytest.approx(0.5)
    assert result["weighted"] == pytest.approx(0.1 * 0.5 + 0.8)
    assert result["weighted_unsupported"] == pytest.approx(0.1 * 0.5 + 0.1 + 0.8)


def test_no_comparison_before_every_sentence_is_labelled():
    with pytest.raises(ValueError, match="1 sentence"):
        second.compare(key_of("US", {"U": 1, "S": 1}), answers_of("U"))


def test_a_sample_is_drawn_only_once(tmp_path):
    (tmp_path / "key.json").write_text(json.dumps({}))
    with pytest.raises(ValueError, match="only once"):
        second.draw_sample(tmp_path, tmp_path)
