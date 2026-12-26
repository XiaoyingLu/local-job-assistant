"""The pages' source, checked without running Streamlit."""
import ast
from pathlib import Path

import pytest

PAGES = sorted((Path(__file__).parents[1] / "frontend").glob("*.py"))


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_no_expression_is_printed_by_accident(page):
    # Streamlit shows the value of a bare expression on the page. For `st.info(...) if x else
    # st.caption(...)` that is the help text of a Streamlit object.
    bare = [node.lineno for node in ast.walk(ast.parse(page.read_text(encoding="utf-8")))
            if isinstance(node, ast.Expr)
            and not isinstance(node.value, (ast.Call, ast.Constant, ast.Yield))]
    assert bare == []
