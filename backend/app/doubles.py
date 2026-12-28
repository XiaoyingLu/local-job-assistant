"""Tells whether a posting found by a search is also open on the board of a watched company:
the same company and title, compared by their words alone."""
import re
import unicodedata
from backend.app.posting_filters import comparable

# Forms of a company, as they are written without punctuation. Only left out at the end of a name.
FORMS = set("""
    ab ag aps as asa bv co company corp corporation gmbh inc incorporated kg kk limited llc llp lp
    ltd ltda nv oy oyj plc private pte pty pvt sa sarl sas se spa srl ulc
""".split())


def know_doubles(conn) -> None:
    """Let queries on this connection ask is_double(company, title): whether a watched board has
    an open posting of that company and title, whatever the user decided on it. A posting without
    a company is none."""
    # Boards can have thousands of postings, so only those of companies that searches found.
    found = {company_words(row["company"])
             for row in conn.execute("SELECT DISTINCT company FROM search_postings")}
    on_boards = set()
    for watched in conn.execute("SELECT id, name FROM watched_companies").fetchall():
        company = company_words(watched["name"])
        if company in found:
            on_boards.update((company, title_words(row["title"])) for row in conn.execute(
                "SELECT title FROM board_postings WHERE open AND company_id=?", (watched["id"],)))
    conn.create_function("is_double", 2, lambda company, title: bool(company and on_boards) and (
        company_words(company), title_words(title)) in on_boards)


def company_words(name: str) -> str:
    words = title_words(name.replace("/", "")).split()  # as in "A/S"
    end = len(words)
    while end and words[end - 1] in FORMS:
        end -= 1
    return " ".join(words[:end] or words)  # a name can be nothing but such a word


def title_words(text: str) -> str:
    """The text without case and punctuation. "C", "C++" and "C#" stay apart."""
    text = comparable(text)
    plain = re.sub(r"(?<=\w)\+\+", " plusplus ", text)
    plain = re.sub(r"(?<=\w)#", " sharp ", plain)
    plain = re.sub("[.'’]", "", plain)  # within a word, as in "S.A." or "Women's"
    # By category, since a sign that is part of a letter in some scripts is not in "\w".
    plain = "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in plain)
    return " ".join(plain.split()) or text
