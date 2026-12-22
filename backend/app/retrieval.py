"""Optional semantic ranking of verified evidence with local Ollama embeddings."""
import hashlib
import json
import math
import sqlite3
from backend.app.config import settings
from backend.app.ollama_client import embed


def evidence_text(item: dict) -> str:
    """The text embedded for one evidence record."""
    parts = [
        item.get("company", ""), item.get("project", ""), item.get("role", ""),
        item.get("category", ""), item.get("content", ""), ", ".join(item.get("skills", [])),
    ]
    return " | ".join(p for p in parts if p)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def item_vectors(conn, items: list[dict], model: str) -> dict[int, list[float]]:
    """Return an embedding per item, reusing cached vectors whose text is unchanged."""
    hashes = {
        item["id"]: hashlib.sha256(evidence_text(item).encode()).hexdigest() for item in items
    }
    cached = {
        row["item_id"]: row for row in conn.execute(
            "SELECT item_id, content_hash, vector FROM experience_embeddings WHERE model=?",
            (model,)
        )
    }
    vectors, stale = {}, []
    for item in items:
        row = cached.get(item["id"])
        if row and row["content_hash"] == hashes[item["id"]]:
            vectors[item["id"]] = json.loads(row["vector"])
        else:
            stale.append(item)
    if stale:
        fresh = embed([evidence_text(item) for item in stale], model=model)
        for item, vector in zip(stale, fresh):
            vectors[item["id"]] = vector
            conn.execute(
                """INSERT OR REPLACE INTO experience_embeddings
                (item_id, model, content_hash, vector) VALUES (?, ?, ?, ?)""",
                (item["id"], model, hashes[item["id"]], json.dumps(vector))
            )
    return vectors


def select_evidence(conn, items: list[dict], job_description: str) -> tuple[list[dict], dict]:
    """Pick the evidence records to send to the model.

    Returns the chosen items (most relevant first when ranked) and a description of
    how they were chosen. Any embedding failure falls back to sending every record,
    so retrieval can never block tailoring.
    """
    model, top_k = settings.ollama_embed_model, settings.evidence_top_k
    info = {"mode": "all", "model": "", "considered": len(items), "used": len(items)}
    if not model or not items or len(items) <= top_k:
        return items, info
    try:
        vectors = item_vectors(conn, items, model)
        query = embed([job_description], model=model)[0]
    except (RuntimeError, sqlite3.Error) as exc:
        info["note"] = f"Semantic retrieval unavailable, used all records: {exc}"
        return items, info
    scored = sorted(items, key=lambda item: cosine(query, vectors[item["id"]]), reverse=True)
    chosen = scored[:top_k]
    info.update(mode="semantic", model=model, used=len(chosen))
    return chosen, info
