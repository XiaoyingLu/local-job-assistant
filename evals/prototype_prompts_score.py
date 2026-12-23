"""PROTOTYPE - throwaway. Today's word checks (minus the four filler words) on the
prototype_prompts drafts, next to hand labels in prompt_runs/labels.jsonl."""
import json, collections
from pathlib import Path
from evals.run_eval import recheck_output
from backend.app.services import FLAG_KINDS
P = Path("evals/cases/private"); FILL = {"at", "also", "where", "such"}
labels = [json.loads(x) for x in (P / "prompt_runs/labels.jsonl").read_text().splitlines() if x]
seen = 0
for variant in ("baseline-resume", "resume", "baseline-letter", "strict", "joblink"):
    flagged = total = 0; n = collections.Counter(); words = []
    runs = {} if variant.startswith("baseline") else json.loads((P / f"prompt_runs/{variant}.json").read_text())
    for f in sorted(P.glob("fictional_*-*.json")):
        case = json.loads(f.read_text()); letter = variant not in ("resume", "baseline-resume")
        out = runs[case["name"]]["output"] if runs else case["mock_letter_response" if letter else "mock_response"]
        for v, t in recheck_output(case, **{"letter" if letter else "draft": out}):
            fl = {k: [w for w in v[k] if str(w).lower() not in FILL] for k in FLAG_KINDS}
            fl = {k: w for k, w in fl.items() if w}
            total += 1; flagged += bool(fl)
            for l in labels:
                if (l["variant"], l["case"]) == (variant, case["name"]) and l["claim"] in t:
                    seen += 1; n[l["cls"]] += 1; print("  ", variant, l["cls"], repr(l["claim"]), "flags in passage:", fl)
        words.append(sum(len(p["text"].split()) for p in out["paragraphs"]) if letter else len(out["suggested_bullets"]))
    print(f"{variant}: labels {dict(n)} | passages flagged {flagged}/{total} | {'words' if letter else 'bullets'} {words} mean {sum(words)/8:.0f}")
assert seen == len(labels), (seen, len(labels))
