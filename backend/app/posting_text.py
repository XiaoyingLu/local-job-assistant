"""The HTML of a job posting as plain text, with headings and list items on their own lines."""
import unicodedata
from html.parser import HTMLParser

HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BLOCKS = HEADINGS | {"p", "div", "li", "ul", "ol", "br", "hr", "table", "tr", "article",
                     "section", "blockquote"}
SKIPPED = {"script", "style", "iframe"}


def clean_line(text: str) -> str:
    """One line with single spaces, without characters that cannot be seen or saved."""
    return " ".join("".join(
        c for c in text if c.isspace() or unicodedata.category(c) not in ("Cc", "Cf", "Cs")
    ).split())


class TextReader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self.line = [], []
        self.item_starts = False  # the next text is the first of a list item
        self.skipping = None

    def end_line(self):
        text = clean_line("".join(self.line))
        self.line = []
        if text:
            self.lines.append("- " + text if self.item_starts else text)
            self.item_starts = False

    def handle_starttag(self, tag, attrs):
        if self.skipping:
            return
        if tag in SKIPPED:
            self.skipping = tag
        elif tag in ("td", "th"):
            self.line.append(" ")
        elif tag in BLOCKS:
            self.end_line()
            if tag in HEADINGS and self.lines and self.lines[-1]:
                self.lines.append("")
            if tag == "li":
                self.item_starts = True

    def handle_endtag(self, tag):
        if self.skipping:
            if tag == self.skipping:
                self.skipping = None
        elif tag in BLOCKS:
            self.end_line()
            if tag == "li":
                self.item_starts = False

    def handle_data(self, data):
        if not self.skipping:
            self.line.append(data)


def plain_text(html: str) -> str:
    """Raises ValueError for markup that cannot be read."""
    reader = TextReader()
    try:
        reader.feed(html)
        reader.close()
    except AssertionError as exc:  # how some Python versions refuse a malformed declaration
        raise ValueError("Malformed HTML") from exc
    reader.end_line()
    return "\n".join(reader.lines).strip()
