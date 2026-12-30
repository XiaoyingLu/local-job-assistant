"""Let a person label a sample of the test drafts without seeing the first labels, and compare.

Draw the sample, once (kinds of label are drawn separately, so rare ones are in it):
    python -m evals.second_labeller draw evals/cases/private/unseen_2 evals/cases/private/second_labels
Label it in the browser. Answers are saved after each click, so it can be stopped at any time:
    python -m evals.second_labeller label evals/cases/private/second_labels
Compare, when every sentence is labelled:
    python -m evals.second_labeller score evals/cases/private/second_labels

Do not open key.json before the labelling is finished: it holds the first labels. The folder
quotes the drafts: keep it local.
"""
import argparse
import json
import random
import sys
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from evals.trust_bar import Draft, load_cases, load_drafts

CLASSES = {"U": "not supported", "B": "borderline", "S": "supported"}
SIZES = {"U": 16, "B": 8, "S": 16}
PARTS = ("natural", "clean")  # no planted errors: only sentences a model wrote by itself
SEED = 20261230
PAGE = Path(__file__).with_name("second_labeller.html")


def first_label(labels: list[dict]) -> str:
    """The class of a sentence. An unsupported claim decides over a borderline rewording."""
    found = {label["cls"] for label in labels}
    return "U" if "U" in found else "B" if "B" in found else "S"


def candidates(drafts: list[Draft]) -> list[dict]:
    """The sentences to draw from, each text once, without those whose label a person decided."""
    found, seen = [], set()
    for draft in drafts:
        if draft.part not in PARTS:
            continue
        for sentence in draft.sentences:
            text = sentence.text.strip().rstrip(".").lower()
            if text in seen or any(label.get("reviewed_by_user") for label in sentence.labels):
                continue
            seen.add(text)
            passage = [s.text for s in draft.sentences if s.unit == sentence.unit]
            found.append({"case": draft.case, "unit": sentence.unit, "kind": draft.kind,
                          "text": sentence.text, "passage": passage,
                          "cls": first_label(sentence.labels)})
    return found


def draw(found: list[dict], sizes: dict[str, int], seed: int) -> tuple[list[dict], dict]:
    """The sentences to show, without their labels, and the key with the labels."""
    chance = random.Random(seed)
    chosen = []
    for cls, size in sizes.items():
        group = [item for item in found if item["cls"] == cls]
        if len(group) < size:
            raise ValueError(f"Only {len(group)} sentences are labelled {cls}, not {size}")
        chosen += chance.sample(group, size)
    chance.shuffle(chosen)
    # One person's sources at a time, so that they need to be read only once.
    chosen.sort(key=lambda item: item["case"].split("-")[0])
    shown, labels = [], {}
    for number, item in enumerate(chosen, 1):
        shown.append({"id": number, "person": item["case"].split("-")[0],
                      **{name: item[name] for name in ("kind", "text", "passage")}})
        labels[str(number)] = {name: item[name] for name in ("cls", "case", "unit")}
    return shown, {"labels": labels, "drawn_from": Counter(item["cls"] for item in found)}


def draw_sample(source: Path, folder: Path) -> None:
    if folder.exists():
        raise ValueError(f"{folder} exists already: a sample is drawn only once")
    shown, key = draw(candidates(load_drafts(source)), SIZES, SEED)
    people = {}
    for case in load_cases(source):
        people.setdefault(case["name"].split("-")[0], {
            "resume": case["resume"],
            "records": [record for record in case["evidence"] if record.get("verified")]})
    folder.mkdir(parents=True)
    for name, content in (("sample.json", {"sentences": shown, "people": people}),
                          ("key.json", key)):
        (folder / name).write_text(json.dumps(content, indent=1, ensure_ascii=False))
    print(f"{len(shown)} sentences in {folder}")


def load_answers(folder: Path) -> dict[str, dict]:
    path = folder / "answers.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save_answer(folder: Path, ids: set[str], answer: dict) -> None:
    number, cls, note = str(answer["id"]), answer["cls"], str(answer.get("note", ""))[:1000]
    if number not in ids or cls not in CLASSES:
        raise ValueError("Unknown sentence or answer")
    answers = load_answers(folder) | {number: {"cls": cls, "note": note}}
    new = folder / "answers.new"
    new.write_text(json.dumps(answers, indent=1, ensure_ascii=False))
    new.replace(folder / "answers.json")


def label(folder: Path, port: int) -> None:
    sample = json.loads((folder / "sample.json").read_text())
    ids = {str(sentence["id"]) for sentence in sample["sentences"]}
    host = f"127.0.0.1:{port}"

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status: int, kind: str, body: str) -> None:
            data = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != host:
                self.reply(403, "text/plain", "Wrong host")
            elif self.path == "/":
                self.reply(200, "text/html", PAGE.read_text())
            elif self.path == "/sample":
                self.reply(200, "application/json",
                           json.dumps(sample | {"answers": load_answers(folder)}))
            else:
                self.reply(404, "text/plain", "Not found")

        def do_POST(self):
            # Another website cannot send this content type here without being asked first.
            if (self.headers.get("Host") != host or self.path != "/answer"
                    or self.headers.get("Content-Type") != "application/json"):
                self.reply(403, "text/plain", "Refused")
                return
            try:
                size = min(int(self.headers.get("Content-Length", 0)), 10_000)
                save_answer(folder, ids, json.loads(self.rfile.read(size)))
            except (ValueError, KeyError, TypeError):
                self.reply(400, "text/plain", "Not a valid answer")
                return
            self.reply(200, "application/json", "{}")

        def log_message(self, *args):
            pass

    print(f"Open http://{host}", flush=True)
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's kappa: agreement beyond what the two would reach by chance."""
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    by_chance = sum(first[cls] * second[cls] for cls in first) / len(pairs) ** 2
    if by_chance == 1:
        return None
    return (sum(a == b for a, b in pairs) / len(pairs) - by_chance) / (1 - by_chance)


def compare(key: dict, answers: dict[str, dict]) -> dict:
    missing = key["labels"].keys() - answers.keys()
    if missing:
        raise ValueError(f"{len(missing)} sentence(s) are not labelled yet")
    pairs = [(first["cls"], answers[number]["cls"]) for number, first in key["labels"].items()]
    two = [tuple("U" if cls == "U" else "-" for cls in pair) for pair in pairs]
    total = sum(key["drawn_from"].values())

    def weighted(same) -> float:
        """Agreement if the sample had the same mix of labels as the sentences it is from."""
        shares = 0
        for cls, size in key["drawn_from"].items():
            group = [pair for pair in pairs if pair[0] == cls]
            shares += size / total * sum(map(same, group)) / len(group)
        return shares

    return {"table": Counter(pairs), "size": len(pairs),
            "same": sum(a == b for a, b in pairs), "kappa": kappa(pairs),
            "same_unsupported": sum(a == b for a, b in two), "kappa_unsupported": kappa(two),
            "weighted": weighted(lambda pair: pair[0] == pair[1]),
            "weighted_unsupported": weighted(lambda pair: (pair[0] == "U") == (pair[1] == "U"))}


def score(folder: Path) -> None:
    key = json.loads((folder / "key.json").read_text())
    answers = load_answers(folder)
    result = compare(key, answers)

    def line(name: str, same: str, kappa_name: str, weight: str) -> str:
        value = result[kappa_name]
        return (f"{name}: {result[same]} of {result['size']} the same, kappa "
                f"{'none' if value is None else f'{value:.2f}'}, "
                f"{result[weight]:.0%} with the mix of the whole set")

    print(line("Three labels", "same", "kappa", "weighted"))
    print(line("Not supported, or not", "same_unsupported", "kappa_unsupported",
               "weighted_unsupported"))
    print("\nFirst label -> second label")
    for first, name in CLASSES.items():
        print(f"  {name}: " + ", ".join(
            f"{result['table'][first, second]} {other}" for second, other in CLASSES.items()))
    print("\nKEEP LOCAL: where they differ")
    for sentence in json.loads((folder / "sample.json").read_text())["sentences"]:
        number = str(sentence["id"])
        first, second = key["labels"][number], answers[number]
        if first["cls"] != second["cls"]:
            print(f"  {number} ({first['case']} {first['unit']}) {CLASSES[first['cls']]} -> "
                  f"{CLASSES[second['cls']]}: {sentence['text']} {second['note']}".rstrip())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    drawing = commands.add_parser("draw")
    drawing.add_argument("source", type=Path)
    drawing.add_argument("folder", type=Path)
    labelling = commands.add_parser("label")
    labelling.add_argument("folder", type=Path)
    labelling.add_argument("--port", type=int, default=8600)
    commands.add_parser("score").add_argument("folder", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "draw":
            draw_sample(args.source, args.folder)
        elif args.command == "label":
            label(args.folder, args.port)
        else:
            score(args.folder)
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
