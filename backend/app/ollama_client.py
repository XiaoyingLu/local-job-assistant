import requests
from backend.app.config import settings

SYSTEM_PROMPT = (
    "You are a careful resume assistant. Use the supplied resume and experience "
    "evidence as the only source of facts. Never invent skills, tools, employers, dates, "
    "responsibilities, seniority or metrics. If evidence is missing, say so. "
    "Return valid JSON when asked."
)

def generate(prompt: str, json_mode: bool = False) -> str:
    payload = {
        "model": settings.ollama_model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt}
        ],
        "stream": False,
        "options": {"temperature": 0.2}
    }
    if json_mode:
        payload["format"] = "json"
    try:
        response = requests.post(
            f"{settings.ollama_base_url}/api/chat",
            json=payload,
            timeout=180
        )
        response.raise_for_status()
        return response.json()["message"]["content"]
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Cannot reach Ollama at {settings.ollama_base_url}. "
            "Start Ollama and check that the configured model is installed."
        ) from exc
