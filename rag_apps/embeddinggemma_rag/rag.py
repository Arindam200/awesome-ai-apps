"""RAG core: EmbeddingGemma for retrieval, Nebius Token Factory for generation.

Documents are chunked and embedded locally with Google's EmbeddingGemma
(308M params, runs on CPU / Apple Silicon). Vectors live in memory as a numpy
matrix, so there is no vector database to set up. Retrieved chunks are passed
to a Nebius-hosted LLM, which answers with inline [n] citations.
"""

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO

import numpy as np
from openai import OpenAI
from pypdf import PdfReader
from sentence_transformers import SentenceTransformer

NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "google/embeddinggemma-300m")

# EmbeddingGemma is trained with Matryoshka Representation Learning, so its
# 768-dim vectors can be truncated to 512/256/128 with little quality loss.
EMBEDDING_DIMS = [768, 512, 256, 128]

# Reasoning models think before they answer. Keep the thinking short so the answer
# streams quickly and fits in max_tokens (DeepSeek V4.1 Flash only honours "none").
REASONING_EFFORT = {
    "deepseek-ai/DeepSeek-V4.1-Flash-1017": "none",
    "zai-org/GLM-5.3-Flash": "low",
    "openai/gpt-oss-120b": "low",
}

CHUNK_WORDS = 250
CHUNK_OVERLAP = 50

SYSTEM_PROMPT = """\
You are a helpful assistant that answers questions using ONLY the provided context.
Each context passage is numbered like [1], [2]. Cite the passages you use inline,
e.g. "The warranty lasts two years [2]." If the context does not contain the
answer, say so plainly instead of guessing. Keep answers concise and well formatted."""


@dataclass
class Chunk:
    text: str
    source: str
    page: int | None = None


# ---------------------------------------------------------------------------
# Loading & chunking
# ---------------------------------------------------------------------------


def read_pages(name: str, data: bytes) -> list[tuple[int | None, str]]:
    """Return (page_number, text) pairs. Plain-text files are a single page."""
    if name.lower().endswith(".pdf"):
        reader = PdfReader(BytesIO(data))
        return [(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages)]
    return [(None, data.decode("utf-8", errors="ignore"))]


def chunk_text(text: str, size: int = CHUNK_WORDS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    words = re.sub(r"\s+", " ", text).strip().split(" ")
    if not words or words == [""]:
        return []
    step = max(1, size - overlap)
    return [" ".join(words[i : i + size]) for i in range(0, max(1, len(words) - overlap), step)]


def chunk_files(files: list[tuple[str, bytes]]) -> list[Chunk]:
    chunks = []
    for name, data in files:
        for page, text in read_pages(name, data):
            chunks.extend(Chunk(text=c, source=name, page=page) for c in chunk_text(text))
    return chunks


# ---------------------------------------------------------------------------
# Embeddings (local EmbeddingGemma)
# ---------------------------------------------------------------------------


def load_embedder(model_id: str = EMBEDDING_MODEL) -> SentenceTransformer:
    return SentenceTransformer(model_id, token=os.getenv("HF_TOKEN") or None)


def _normalize(vectors: np.ndarray) -> np.ndarray:
    return vectors / np.linalg.norm(vectors, axis=-1, keepdims=True).clip(min=1e-12)


def embed_documents(embedder: SentenceTransformer, chunks: list[Chunk]) -> np.ndarray:
    """Embed at full 768 dims once; smaller sizes are sliced at query time."""
    # encode_document applies EmbeddingGemma's "title: none | text: " prompt.
    vectors = embedder.encode_document(
        [c.text for c in chunks], batch_size=16, convert_to_numpy=True
    )
    return _normalize(vectors.astype(np.float32))


def search(
    embedder: SentenceTransformer,
    index: np.ndarray,
    query: str,
    top_k: int = 4,
    dim: int = 768,
) -> list[tuple[int, float]]:
    """Cosine search over Matryoshka-truncated vectors. Returns (chunk_idx, score)."""
    # encode_query applies EmbeddingGemma's "task: search result | query: " prompt.
    q = embedder.encode_query(query, convert_to_numpy=True).astype(np.float32)
    q = _normalize(q[:dim])
    docs = _normalize(index[:, :dim])
    scores = docs @ q
    top = np.argsort(-scores)[:top_k]
    return [(int(i), float(scores[i])) for i in top]


# ---------------------------------------------------------------------------
# Generation (Nebius Token Factory)
# ---------------------------------------------------------------------------


def build_context(chunks: list[Chunk], hits: list[tuple[int, float]]) -> str:
    parts = []
    for n, (idx, _) in enumerate(hits, start=1):
        c = chunks[idx]
        where = f"{c.source}, page {c.page}" if c.page else c.source
        parts.append(f"[{n}] ({where})\n{c.text}")
    return "\n\n".join(parts)


def stream_answer(
    api_key: str,
    model: str,
    question: str,
    context: str,
    history: list[dict] | None = None,
) -> Iterator[str]:
    client = OpenAI(base_url=NEBIUS_BASE_URL, api_key=api_key)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages += (history or [])[-6:]
    messages.append(
        {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {question}"}
    )
    extra = {"reasoning_effort": REASONING_EFFORT[model]} if model in REASONING_EFFORT else {}
    stream = client.chat.completions.create(
        model=model, messages=messages, temperature=0.2, max_tokens=1500, stream=True, **extra
    )
    wrote = False
    for event in stream:
        if event.choices and event.choices[0].delta.content:
            wrote = True
            yield event.choices[0].delta.content
    if not wrote:
        yield "_The model returned no answer (it may have used its whole token budget thinking). Try again or pick another model._"
