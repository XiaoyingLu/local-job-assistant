"""PROTOTYPE - throwaway. Rule check for work placed under the wrong employer: match each
letter sentence to its closest source fact and compare employers with the last one named."""
import json, re
from pathlib import Path
from backend.app import services as s
P = Path("evals/cases/private")
def facts(case):
    out, employer = [], None
    for line in s.resume_lines(case["resume"]):
        m = re.search(r"Company [A-Z]\b", line)
        if s.is_position_line(line) and m: employer = m.group()
        elif s.is_heading(line): employer = None
        elif employer: out.append((employer, s.specific_keys(line)))
    return out + [(e["company"], s.specific_keys(e["content"])) for e in case["evidence"]]
for variant in ("baseline", "strict", "joblink", "grouped", "short"):
    runs = {} if variant == "baseline" else json.loads((P / f"prompt_runs/{variant}.json").read_text())
    hits = n = 0
    for f in sorted(P.glob("fictional_*-*.json")):
        case = json.loads(f.read_text()); F = facts(case)
        letter = runs[case["name"]]["output"] if runs else case["mock_letter_response"]
        for p in letter["paragraphs"]:
            named = None
            for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z])", p["text"]):
                m = [c for c in re.findall(r"Company [A-Z]\b", sent) if c in {e for e, _ in F}]
                if m: named = m[-1]
                k = s.specific_keys(sent); best = max(F, key=lambda x: len(k & x[1])); n += 1
                if named and len(k & best[1]) >= 3 and best[0] != named and not re.search("course", sent, re.I):
                    hits += 1; print("  ", variant, case["name"], f"under {named}, source says {best[0]}:", sent[:130])
    print(variant, "sentences", n, "flagged", hits)
