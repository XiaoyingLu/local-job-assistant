"""Two clicks at almost the same time. Streamlit can run the callback of the second while that of
the first still waits for the backend, as when a press of the button also leaves the text box."""
import sys
import threading
from pathlib import Path
import pytest

FRONTEND = str(Path(__file__).resolve().parents[1] / "frontend")
if FRONTEND not in sys.path:
    sys.path.insert(0, FRONTEND)
import saved_work  # noqa: E402
import side_panel  # noqa: E402

PLACE = ("bullet", 0, 0)


def draft(text):
    return {"suggested_bullets": [{"sentences": [
        {"text": text, "needs_attention": 0, "judge": "not_flagged"}]}]}


class Answer:
    def __init__(self, body, status=200):
        self.status_code, self.ok, self.body = status, status < 400, body
        self.text = str(body)

    def json(self):
        return self.body


class Backend:
    """Saves a draft only if the page has seen the newest version, like the real one."""
    def __init__(self):
        self.version, self.text, self.revised, self.refused = 1, "Contributed to it", 0, 0
        self.choices = None
        self.slow = "put"  # the first of these requests waits for go_on before its answer
        self.first_is_waiting, self.go_on = threading.Event(), threading.Event()

    def wait(self, kind):
        if kind == self.slow and not self.first_is_waiting.is_set():
            self.first_is_waiting.set()
            assert self.go_on.wait(5)

    def request(self, method, url, json, **options):
        assert (method, url.rsplit("/", 1)[1]) == ("POST", "revise")
        self.revised += 1
        self.wait("revise")
        return Answer({"selected": None, "draft": draft(json["text"])})

    def put(self, url, json, **options):
        if json["version"] != self.version:
            self.refused += 1
            return Answer({"detail": "newer"}, 409)
        self.version += 1
        self.text = json["draft"]["suggested_bullets"][0]["sentences"][0]["text"]
        self.choices = json["choices"]
        answer = Answer({"version": self.version})
        self.wait("put")  # saved, but the page does not know yet
        return answer


@pytest.fixture
def backend(monkeypatch):
    fake = Backend()
    monkeypatch.setattr(saved_work.requests, "request", fake.request)
    monkeypatch.setattr(saved_work.requests, "put", fake.put)
    monkeypatch.setattr(side_panel.st, "session_state", {"box": "Led it", "keep": False})
    return fake


@pytest.fixture
def document():
    return saved_work.Document("draft", 1, {
        "draft": draft("Contributed to it"), "version": 1, "choices": None})


def at_once(backend, first, second):
    """Run the second callback while the first waits for the backend."""
    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    threads[0].start()
    assert backend.first_is_waiting.wait(5)
    threads[1].start()
    threads[1].join(0.3)  # time to get in between, if it can
    backend.go_on.set()
    for thread in threads:
        thread.join(5)
        assert not thread.is_alive()


@pytest.mark.parametrize("slow", ["revise", "put"])
def test_leaving_the_box_with_a_press_of_its_button_saves_once(backend, document, slow):
    backend.slow = slow
    shown = document.text_id

    def save():
        side_panel.save_edit(document, PLACE, "box", shown)

    at_once(backend, save, save)
    assert (backend.revised, backend.refused, backend.text) == (1, 0, "Led it")
    assert document.error is None and not document.unsaved


def test_a_choice_made_while_an_edit_is_saved_is_kept_with_the_edit(backend, document):
    shown = document.text_id
    at_once(backend, lambda: side_panel.save_edit(document, PLACE, "box", shown),
            lambda: side_panel.set_keep(document, 0, "keep"))
    assert (backend.refused, backend.text) == (0, "Led it")
    assert backend.choices["bullets"][0]["keep"] is False
    assert document.error is None


def test_the_button_tries_again_after_a_failure(backend, document, monkeypatch):
    backend.go_on.set()
    working = backend.request
    monkeypatch.setattr(saved_work.requests, "request",
                        lambda *a, **k: Answer({"detail": "Ollama is away"}, 503))
    side_panel.save_edit(document, PLACE, "box", document.text_id)
    assert document.error and backend.text == "Contributed to it"
    monkeypatch.setattr(saved_work.requests, "request", working)
    side_panel.save_edit(document, PLACE, "box", document.text_id)
    assert backend.text == "Led it"
