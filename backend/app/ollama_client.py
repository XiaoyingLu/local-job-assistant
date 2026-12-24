import requests
from backend.app.config import settings

SYSTEM_PROMPT = (
    "You are a careful resume assistant. Use the supplied resume and experience "
    "evidence as the only source of facts. Never invent skills, tools, employers, dates, "
    "responsibilities, seniority or metrics. If evidence is missing, say so. "
    "Return valid JSON when asked."
)

def generate(prompt: str, json_mode: bool = False, model: str | None = None) -> str:
    model = model or settings.ollama_model
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt}
        ],
        "options": {"temperature": 0.2}
    }
    if json_mode:
        payload["format"] = "json"
    return chat(payload)["message"]["content"]

def chat(payload: dict) -> dict:
    """Ollama's reply to a chat request. RuntimeError when there is none."""
    model = payload["model"]
    try:
        response = requests.post(
            f"{settings.ollama_base_url}/api/chat",
            json={**payload, "stream": False},
            timeout=settings.ollama_timeout
        )
        response.raise_for_status()
        return response.json()
    except requests.Timeout as exc:
        raise RuntimeError(
            f"Ollama model '{model}' did not answer within "
            f"{settings.ollama_timeout}s. Increase OLLAMA_TIMEOUT or use a faster model."
        ) from exc
    except requests.HTTPError as exc:
        raise RuntimeError(
            f"Ollama returned an error for model '{model}': "
            f"{exc.response.text[:300] if exc.response is not None else exc}"
        ) from exc
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Cannot reach Ollama at {settings.ollama_base_url}. "
            f"Start Ollama and check that model '{model}' is installed."
        ) from exc

def embed(texts: list[str], model: str | None = None) -> list[list[float]]:
    model = model or settings.ollama_embed_model
    try:
        response = requests.post(
            f"{settings.ollama_base_url}/api/embed",
            json={"model": model, "input": texts},
            timeout=120
        )
        response.raise_for_status()
        vectors = response.json()["embeddings"]
    except (requests.RequestException, KeyError, ValueError) as exc:
        raise RuntimeError(
            f"Cannot get embeddings from Ollama model '{model}'. "
            "Pull it with `ollama pull` or clear OLLAMA_EMBED_MODEL."
        ) from exc
    if len(vectors) != len(texts):
        raise RuntimeError("Ollama returned an unexpected number of embeddings")
    return vectors
