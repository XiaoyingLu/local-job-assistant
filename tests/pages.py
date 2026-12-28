"""Finding things on the page in tests with Streamlit's test tool."""


def tab(page, name):
    """A tab by its name, without the number in front of it."""
    return next(t for t in page.tabs if t.label.split(". ", 1)[-1] == name)
