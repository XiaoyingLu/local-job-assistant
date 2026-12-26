"""Words the user confirmed, each for the one source fact it describes, and whole sentences.

A confirmation applies while the fact is as it was when confirmed. After an edit it is
kept, so that the flag can say why it is back."""
from dataclasses import dataclass
from backend.app.source_facts import SourceFact, closest_fact, same_employer


def same_fact(a: SourceFact, b: SourceFact) -> bool:
    """Whether two sources state one fact: the same text, apart from the spacing that text
    extraction changes, for the same employer. A record may repeat a resume line."""
    return a.text.split() == b.text.split() and same_employer(a.employer, b.employer)


@dataclass(frozen=True)
class WordConfirmation:
    key: str  # canonical() of the word
    source: SourceFact  # as it was when confirmed

    def lapsed_for(self, source: SourceFact, facts: list[SourceFact]) -> bool:
        """Whether source is what the confirmed fact became. A record keeps its id. A
        resume line has none, so it must be gone, and source the line most
        like it, first among those for the same employer."""
        if self.source.record_id is not None or source.record_id is not None:
            return (self.source.record_id == source.record_id
                    and not same_fact(self.source, source))
        lines = [fact for fact in facts if fact.record_id is None]
        if any(same_fact(self.source, line) for line in lines):
            return False
        same_job = [line for line in lines if same_employer(line.employer, self.source.employer)]
        return source == (closest_fact(self.source.text, same_job, [])
                          or closest_fact(self.source.text, lines, []))


@dataclass(frozen=True)
class SentenceConfirmation:
    """A sentence the judge flagged that the user says is accurate. It clears only that flag."""
    sentence: str
    source: SourceFact | None  # as it was when confirmed; None when no source matched

    def covers(self, sentence: str, source: SourceFact | None) -> bool:
        return self.is_for(sentence) and (
            source is None if self.source is None
            else source is not None and same_fact(self.source, source))

    def is_for(self, sentence: str) -> bool:
        return self.sentence.split() == sentence.split()

    def source_unchanged(self, facts: list[SourceFact]) -> bool:
        """Whether the sources still hold its source, or still none that matches."""
        if self.source is None:
            return closest_fact(self.sentence, facts, []) is None
        return any(same_fact(self.source, fact) for fact in facts)


def lapsed(reason: str, source: SourceFact | None) -> dict:
    """Why a confirmation no longer applies, with its source as it was."""
    return {"reason": reason, "source_text": source.text if source else "",
            "employer": source.employer if source else ""}


@dataclass(frozen=True)
class Confirmations:
    words: tuple[WordConfirmation, ...] = ()  # oldest first
    sentences: tuple[SentenceConfirmation, ...] = ()  # oldest first
    # Keys of the words confirmed for every source, before a confirmation was for one source.
    # Kept as history: they clear nothing.
    everywhere: frozenset[str] = frozenset()
    # Every verified record, also those a draft was not given: a sentence must not pass for
    # a confirmed fact because the fact it really restates was left out.
    records: tuple[dict, ...] = ()

    def covers(self, key: str, source: SourceFact | None) -> bool:
        return source is not None and any(
            c.key == key and same_fact(c.source, source) for c in self.words)

    def earlier(self, key: str, source: SourceFact | None, facts: list[SourceFact],
                confirmable: bool) -> dict | None:
        """Why a word the user confirmed before is flagged again. That a source changed is
        said even if the word can no longer be confirmed for it."""
        if source is not None:
            for c in reversed(self.words):
                if c.key == key and c.lapsed_for(source, facts):
                    return lapsed("source_changed", c.source)
        if confirmable and key in self.everywhere:
            return {"reason": "confirmed_everywhere"}
        return None

    def covers_sentence(self, sentence: str, source: SourceFact | None) -> bool:
        return any(c.covers(sentence, source) for c in self.sentences)

    def earlier_sentence(self, sentence: str, facts: list[SourceFact]) -> dict | None:
        """Why a sentence the user confirmed before is flagged again: its source changed, or
        another one matches it better now."""
        for c in reversed(self.sentences):
            if c.is_for(sentence):
                return lapsed("other_source" if c.source_unchanged(facts) else "source_changed",
                              c.source)
        return None
