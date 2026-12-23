"""Words the user confirmed, each for the one source fact it describes.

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
class Confirmations:
    words: tuple[WordConfirmation, ...] = ()  # oldest first
    # Keys of the words confirmed for every source, which today's checks still accept.
    # Kept as history: they clear nothing here.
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
                    return {"reason": "source_changed", "source_text": c.source.text,
                            "employer": c.source.employer}
        if confirmable and key in self.everywhere:
            return {"reason": "confirmed_everywhere"}
        return None
