"""PROTOTYPE - throwaway. Counts and a side-by-side page for prototype_judge runs."""
import collections, html, importlib.util, json, re, statistics

from evals.prototype_judge import LABELS, OUT, PAIRS, PRIVATE, cases, sentences, units
from evals.run_eval import verified_evidence
from backend.app import services as s

spec = importlib.util.spec_from_file_location("count_trust_bar", PRIVATE / "count_trust_bar.py")
ctb = importlib.util.module_from_spec(spec); spec.loader.exec_module(ctb)


def overlap(a, b): return a[0] < b[1] and b[0] < a[1]


def merge(spans):
    out = []
    for a, b in sorted(spans):
        if out and a < out[-1][1]: out[-1] = (out[-1][0], max(b, out[-1][1]))
        else: out.append((a, b))
    return out


def load():
    labels = collections.defaultdict(list)
    for line in LABELS.read_text().splitlines():
        if line.strip():
            l = json.loads(line); labels[f"{l['case']}/{l['unit']}"].append(l)
    data = []
    for case in cases():
        for uid, text, v, source in units(case):
            key = f"{case['name']}/{uid}"
            spans = []
            for l in labels[key]:
                at = text.index(l["claim"]); spans.append((at, at + len(l["claim"]), l["cls"], l["claim"]))
            words = ctb.phrases(ctb.positions(v, text, case, uid[0] == "L"), text, "function")
            data.append({"key": key, "case": case["name"], "part": uid[0], "text": text, "source": source,
                         "labels": spans, "words": words})
    return data


def score(data, flags_of):
    """Claims caught/missed and false flags per draft, per part (R/L)."""
    n = {p: collections.Counter() for p in "RL"}
    false = {p: collections.Counter() for p in "RL"}
    for u in data:
        flags = merge(flags_of(u)); p = u["part"]; false[p][u["case"]] += 0
        for a, b, cls, _ in u["labels"]:
            n[p][cls + ("c" if any(overlap(f, (a, b)) for f in flags) else "m")] += 1
        false[p][u["case"]] += sum(not any(overlap(f, l) for l in u["labels"]) for f in flags)
    return n, false


def row(name, data, flags_of):
    n, false = score(data, flags_of)
    cells = []
    for p in "RL":
        f = list(false[p].values())
        cells.append(f"{n[p]['Uc']:3}/{n[p]['Uc'] + n[p]['Um']:<3} {n[p]['Bc']:2}/{n[p]['Bc'] + n[p]['Bm']:<2} "
                     f"{sum(f) / len(f):5.2f} {max(f):3}")
    print(f"{name:42} | {cells[0]} | {cells[1]}")


def report():
    data = load()
    runs = []
    for f in sorted(OUT.glob("*_r*.json")):
        r = json.loads(f.read_text()); r["view"] = ""; runs.append(r)
        if r["judge"].startswith("qwen"):
            k = json.loads(f.read_text()); k["view"] = " verdict"; runs.append(k)
            for x in [*k["units"].values(), *k["pairs"]]:
                x["flags"] = [y for y in x["flags"] if y["verdict"] != "backed"]
    tag = lambda r: f"{r['judge']}{r['view']} t{r['temperature']} r{r['run']}"
    full = [r for r in runs if len(r["units"]) == len(data)]
    get = lambda r: lambda u: [(f["start"], f["end"]) for f in r["units"][u["key"]]["flags"] if f["start"] is not None]

    print("MADE-UP PAIRS (flagged / total; last column should be 0)")
    kinds = list(dict.fromkeys(p[0] for p in PAIRS))
    for r in runs:
        if r["pairs"]:
            c = collections.Counter(p[0] for p, x in zip(PAIRS, r["pairs"]) if x["flags"])
            print(f"{tag(r):24}", "  ".join(f"{k}: {c[k]}/{sum(p[0] == k for p in PAIRS)}" for k in kinds))

    print("\nCLAIM LEVEL                                |  RESUME unsup border false/draft worst |  LETTER same")
    row("word checks", data, lambda u: u["words"])
    for r in full:
        if r["judge"].startswith("granite"): continue
        g = get(r)
        row(tag(r), data, g)
        row("   added to word checks", data, lambda u: u["words"] + g(u))
        quotes = [f for x in r["units"].values() for f in x["flags"]]
        print(f"      quotes {len(quotes)}, not in draft {sum(f['start'] is None for f in quotes)}, "
              f"median words {statistics.median([len(f['quote'].split()) for f in quotes] or [0])}, "
              f"unparsed {sum(str(x['raw']).startswith('UNPARSED') for x in r['units'].values())}")

    print("\nSENTENCE LEVEL: sentence flagged at all?      | RESUME bad found, good flagged | LETTER same")
    def level(name, flags_of):
        out = []
        for p in "RL":
            c = collections.Counter()
            for u in data:
                if u["part"] != p: continue
                fl = flags_of(u)
                for sent in sentences(u["text"]):
                    cls = {l[2] for l in u["labels"] if overlap(sent, l)}
                    k = "U" if "U" in cls else "B" if "B" in cls else "ok"
                    c[k, any(overlap(f, sent) for f in fl)] += 1
            out.append(f"{c['U', True]:3}/{c['U', True] + c['U', False]:<3} {c['ok', True]:3}/{c['ok', True] + c['ok', False]:<3}")
        print(f"{name:42} | {out[0]} | {out[1]}")
    level("word checks", lambda u: u["words"])
    for r in full: level(tag(r), get(r))
    print("\nCOMBINATIONS, by sentence (cut-off and rules were chosen on these same drafts)")
    for r in full:
        if r["judge"] == "granite-rules": print(tag(r)); combinations(data, r)
    print("\nWord-check flags kept only in sentences the judge also flags")
    for r in full:
        def kept(u, g=get(r)):
            bad = [x for x in sentences(u["text"]) if any(overlap(x, f) for f in g(u))]
            return [w for w in u["words"] if any(overlap(w, b) for b in bad)]
        row("   " + tag(r), data, kept)

    print("\nTIME, seconds per draft (resume, letter) and slowest passage")
    for r in full:
        t = collections.Counter()
        for k, x in r["units"].items(): t[k.split("/")[1][0]] += x["seconds"]
        print(f"{tag(r):24} {t['R'] / 8:6.1f} {t['L'] / 8:6.1f}   {max(x['seconds'] for x in r['units'].values()):.1f}")

    print("\nVARIATION between runs of the same judge and temperature")
    groups = collections.defaultdict(list)
    for r in full: groups[r["judge"] + r["view"], r["temperature"]].append(r)
    for (j, t), rs in groups.items():
        if len(rs) < 2: continue
        claims = [[any(overlap(f, l) for f in get(r)(u)) for r in rs] for u in data for l in u["labels"] if l[2] == "U"]
        same = sum(len({tuple(sorted(get(r)(u))) for r in rs}) == 1 for u in data)
        print(f"{j} t{t} x{len(rs)}: passages with identical flags {same}/{len(data)}; unsupported claims caught "
              f"every run {sum(map(all, claims))}, some runs {sum(any(c) and not all(c) for c in claims)}, never {sum(not any(c) for c in claims)}")
    page(data, full, get, tag)


STOCK = re.compile(r"^(I am writing to express my (strong )?interest in|I look forward to the opportunity to)", re.I)
QUALIFIED = re.compile(r"coursework|volunteer|hobby|personal project|student", re.I)


def drops_qualifier(sentence, case):
    """Rule: the sentence restates a record labelled as study or volunteering (at least three
    shared specific words, more than any other source line shares) without saying so."""
    wanted = s.specific_keys(sentence)
    records = verified_evidence(case)
    labelled = [e for e in records if QUALIFIED.search(f"{e['category']} {e['role']}")]
    others = s.resume_lines(case["resume"]) + [e["content"] for e in records if e not in labelled]
    best = max((len(wanted & s.specific_keys(e["content"])) for e in labelled), default=0)
    rival = max((len(wanted & s.specific_keys(o)) for o in others), default=0)
    return best >= 3 and best > rival and not re.search(r"course|volunteer|hobby|personal project|student", sentence, re.I)


def combinations(data, r):
    """Sentence flags from Granite plus the two rules, against the word checks."""
    by_name, rows = {c["name"]: c for c in cases()}, []
    for u in data:
        off = 10 if u["text"].startswith("[summary] ") else 0
        body = u["text"][off:]
        for (a, b), (_, p) in zip(sentences(body), r["units"][u["key"]]["raw"]):
            at = (a + off, b + off); labs = [l for l in u["labels"] if overlap(at, l)]
            rows.append({"u": u, "p": p, "bad": any(l[2] == "U" for l in labs), "any": bool(labs),
                         "words": any(overlap(at, w) for w in u["words"]), "stock": bool(STOCK.match(body[a:b])),
                         "rule": drops_qualifier(body[a:b], by_name[u["case"]])})
    def show(name, f):
        out = []
        for part in "RL":
            x = [q for q in rows if q["u"]["part"] == part]
            false = collections.Counter({q["u"]["case"]: 0 for q in x})
            for q in x: false[q["u"]["case"]] += bool(f(q)) and not q["any"]
            out.append(f"{sum(bool(f(q)) and q['bad'] for q in x):2}/{sum(q['bad'] for q in x)} false/draft {sum(false.values()) / 8:.2f} worst {max(false.values())}")
        print(f"   {name:36} | {out[0]} | {out[1]}")
    show("word checks", lambda q: q["words"]); show("dropped-qualifier rule alone", lambda q: q["rule"])
    for th in (.5, .1, .02):
        show(f"judge p>={th}", lambda q: q["p"] >= th)
        both = lambda q: (q["p"] >= th and not q["stock"]) or q["rule"]
        show("  + both rules", both); show("  + both rules + word checks", lambda q: both(q) or q["words"])


def paint(text, spans, labels):
    """Text with flagged spans marked: green caught, amber borderline, red false; missed claims underlined."""
    edges = sorted({0, len(text), *[x for sp in spans for x in sp], *[x for l in labels for x in l[:2]]})
    out = []
    for a, b in zip(edges, edges[1:]):
        flag = next((f for f in spans if overlap(f, (a, b))), None)
        lab = next((l for l in labels if overlap(l, (a, b))), None)
        cls = ""
        if flag:
            hit = {l[2] for l in labels if overlap(l, flag)}
            cls = "good" if "U" in hit else "mid" if "B" in hit else "bad"
        elif lab and not any(overlap(f, lab) for f in spans):
            cls = "miss" if lab[2] == "U" else "missb"
        t = html.escape(text[a:b])
        out.append(f"<span class={cls}>{t}</span>" if cls else t)
    return "".join(out)


def page(data, full, get, tag):
    seen, shown = set(), []
    for r in full:
        if r["judge"] + r["view"] not in seen and not (r["judge"] == "qwen" and not r["view"]):
            seen.add(r["judge"] + r["view"]); shown.append(r)
    rows = []
    for u in data:
        cols = [f"<td>{paint(u['text'], u['words'], u['labels'])}</td>"]
        for r in shown:
            fl = r["units"][u["key"]]["flags"]
            notes = "".join(f"<li><b>{html.escape(f.get('quote', ''))}</b> <i>{html.escape(f['kind'])}</i>: {html.escape(f['reason'])}</li>"
                            for f in fl if f["reason"])
            cols.append(f"<td>{paint(u['text'], merge(get(r)(u)), u['labels'])}<ul>{notes}</ul></td>")
        rows.append(f"<tr class='{'has' if u['labels'] else 'clean'}'><th>{html.escape(u['key'].removeprefix('fictional_'))}</th>{''.join(cols)}</tr>")
    head = "".join(f"<th>{html.escape(x)}</th>" for x in ["", "word checks"] + [tag(r) for r in shown])
    (OUT / "side_by_side.html").write_text(f"""<!doctype html><meta charset=utf-8><title>PROTOTYPE judge comparison</title><style>
body{{font:14px/1.45 system-ui;margin:16px;color:#1b1b1b;background:#fff}}table{{border-collapse:collapse;width:100%;table-layout:fixed}}
td,th{{border:1px solid #ccc;padding:8px;vertical-align:top;text-align:left}}thead th{{position:sticky;top:0;background:#eee}}
th:first-child{{width:70px;font-size:12px}}ul{{padding-left:16px;font-size:12px;color:#444}}
.good{{background:#a8e0b0}}.mid{{background:#ffe08a}}.bad{{background:#ffb3ad}}.miss{{border-bottom:3px solid #c00}}.missb{{border-bottom:3px dotted #b80}}
body.only .clean{{display:none}}</style><h1>PROTOTYPE: word checks and local judges</h1>
<p><span class=good>caught unsupported claim</span> <span class=mid>borderline rewording</span> <span class=bad>false flag</span>
<span class=miss>missed unsupported claim</span> <span class=missb>missed borderline</span></p>
<label><input type=checkbox onchange="document.body.classList.toggle('only',this.checked)"> only passages with a labelled problem</label>
<table><thead><tr>{head}</tr></thead>{''.join(rows)}</table>""")
    print("\nwrote", OUT / "side_by_side.html")
