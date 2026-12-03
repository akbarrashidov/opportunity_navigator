"""Embeddings via Voyage AI (optional). Without VOYAGE_API_KEY, Q&A uses entity-name retrieval only
and the cache matches normalized question text exactly."""
import httpx
from django.conf import settings

URL = "https://api.voyageai.com/v1/embeddings"


def enabled() -> bool:
    return bool(settings.VOYAGE_API_KEY)


def embed(texts: list[str], input_type: str = "document") -> list[list[float]]:
    r = httpx.post(URL, timeout=60, headers={"Authorization": f"Bearer {settings.VOYAGE_API_KEY}"},
                   json={"input": texts, "model": settings.EMBEDDING_MODEL, "input_type": input_type,
                         "output_dimension": settings.EMBEDDING_DIM})
    r.raise_for_status()
    return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
