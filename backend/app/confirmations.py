"""Words the user confirmed, each for the one source fact it describes.

A confirmation applies while the fact's text is the text it was confirmed for. After an
edit it is kept, so that the flag can say why it is back."""
from dataclasses import dataclass
from backend.app.services import specific_keys
from backend.app.source_facts import SourceFact, closest_fact


def same_text(a: str, b: str) -> bool:
    """Whether two source texts differ at most in spacing, which text extraction changes."""
    return a.split() == b.split()


@dataclass(frozen=True)
class WordConfirmation:
    key: str  # canonical() of the word
    record_id: int | None  # None for a resume line, which only its text identifies
    source_text: str

    def covers(self, source: SourceFact) -> bool:
        return self.record_id == source.record_id and same_text(self.source_text, source.text)

    def lapsed_for(self, source: SourceFact, facts: list[SourceFact]) -> bool:
        """Whether source is what the confirmed fact became. A record keeps its id. A
        resume line does not, so its text must be gone from the resume, and source the line
        most like it, with at least half of its specific words."""
        if self.record_id is not None or source.record_id is not None:
            return self.record_id == source.record_id and not self.covers(source)
        lines = [fact for fact in facts if fact.record_id is None]
        if any(self.covers(line) for line in lines):
            return False
        words = specific_keys(self.source_text)
        return (closest_fact(self.source_text, lines, []) == source
                and 2 * len(words & specific_keys(source.text)) >= len(words))


@dataclass(frozen=True)
class Confirmations:
    words: tuple[WordConfirmation, ...] = ()  # oldest first
    # Keys of the words confirmed for every source, which today's checks still accept.
    # Kept as history: they clear nothing here.
    everywhere: frozenset[str] = frozenset()

    def accept(self, key: str, source: SourceFact | None) -> bool:
        return source is not None and any(c.key == key and c.covers(source) for c in self.words)

    def earlier(self, key: str, source: SourceFact | None, facts: list[SourceFact],
                confirmable: bool) -> dict | None:
        """Why a word the user confirmed before is flagged again. That a source changed is
        said even if the word can no longer be confirmed for it."""
        if source is not None:
            for c in reversed(self.words):
                if c.key == key and c.lapsed_for(source, facts):
                    return {"reason": "source_changed", "source_text": c.source_text}
        if confirmable and key in self.everywhere:
            return {"reason": "confirmed_everywhere"}
        return None
