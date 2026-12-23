"""Embedders: a local Ollama model, used automatically when it is available."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import httpx

from tailrd.config import Settings
from tailrd.extras import install_hint, is_installed
from tailrd.llm.ollama import DEFAULT_BASE, is_loopback, list_models

EMBED_BATCH = 32


class Embedder(Protocol):
    name: str  # stored with each vector, so a model change re-embeds everything

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OllamaEmbedder:
    def __init__(self, model: str, base_url: str = "", http: httpx.Client | None = None) -> None:
        self.model = model
        self.name = f"ollama:{model}"
        self._base = (base_url or DEFAULT_BASE).rstrip("/")
        self._http = http

    def embed(self, texts: list[str]) -> list[list[float]]:
        client = self._http or httpx.Client(timeout=120, trust_env=False)
        out: list[list[float]] = []
        for i in range(0, len(texts), EMBED_BATCH):
            reply = client.post(
                f"{self._base}/api/embed",
                json={"model": self.model, "input": texts[i : i + EMBED_BATCH]},
            )
            reply.raise_for_status()
            vectors = reply.json().get("embeddings") or []
            if len(vectors) != len(texts[i : i + EMBED_BATCH]):
                raise httpx.HTTPError("Ollama returned the wrong number of embeddings")
            out.extend([float(x) for x in v] for v in vectors)
        return out


@dataclass(frozen=True)
class EmbedderStatus:
    mode: str  # "keywords + meaning (<model>)" or "keywords only"
    hint: str = ""


def _ollama_base(settings: Settings) -> str:
    return settings.llm_base_url if settings.llm_provider == "ollama" else ""


def _model_installed(model: str, installed: list[str]) -> bool:
    return model in installed or f"{model}:latest" in installed


def embedder_status(settings: Settings, http: httpx.Client | None = None) -> EmbedderStatus:
    """Which search mode is in use, and the one step that would add meaning-based search."""
    if settings.rag_embedder == "off":
        return EmbedderStatus("keywords only", "meaning-based search is off (TAILRD_RAG_EMBEDDER)")
    if not is_installed("rag"):
        return EmbedderStatus("keywords only", f"for meaning-based search: {install_hint('rag')}")
    base = _ollama_base(settings)
    if not is_loopback(base):
        return EmbedderStatus("keywords only", "embeddings only use an Ollama on this computer")
    model = settings.rag_embed_model
    try:
        installed = list_models(base, http)
    except httpx.HTTPError:
        return EmbedderStatus(
            "keywords only", f"start Ollama and run: ollama pull {model} (meaning-based search)"
        )
    if not _model_installed(model, installed):
        return EmbedderStatus("keywords only", f"run: ollama pull {model} (meaning-based search)")
    return EmbedderStatus(f"keywords + meaning ({model})")


def embedder_for(settings: Settings, http: httpx.Client | None = None) -> Embedder | None:
    """The local Ollama embedder when everything is in place, otherwise None (keywords only)."""
    if not embedder_status(settings, http).mode.startswith("keywords + meaning"):
        return None
    return OllamaEmbedder(settings.rag_embed_model, _ollama_base(settings), http)
