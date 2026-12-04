"""Turn text into vectors with a small model that runs on this machine."""

from typing import Protocol

from mcp_server.access import PROJECT_ROOT

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DIMENSIONS = 384
CACHE_DIR = PROJECT_ROOT / ".cache" / "models"


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]:
        """One vector of length 1 per text."""
        ...


class LocalEmbedder:
    """The first use downloads the model (about 90 MB). After that it is local."""

    def __init__(self) -> None:
        # Imported here so that unit tests never load the model library
        from fastembed import TextEmbedding

        self._model = TextEmbedding(MODEL, cache_dir=str(CACHE_DIR))

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for vector in self._model.embed(texts):
            length = float((vector**2).sum()) ** 0.5 or 1.0
            vectors.append((vector / length).tolist())
        return vectors
