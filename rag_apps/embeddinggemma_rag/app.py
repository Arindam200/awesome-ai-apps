"""Chat with your documents: EmbeddingGemma retrieval, Nebius Token Factory generation."""

import base64
import hashlib
import os
import time
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

import rag  # noqa: E402  (reads EMBEDDING_MODEL from the loaded .env)

APP_DIR = Path(__file__).resolve().parent
GEMMA_LOGO = APP_DIR / "assets" / "gemma.png"
NEBIUS_LOGO = APP_DIR / "assets" / "nebius.png"
MODELS = [
    "google/gemma-3-27b-it",
    "Qwen/Qwen3-30B-A3B-Instruct-2507",
    "deepseek-ai/DeepSeek-V4.1-Flash-1017",
    "zai-org/GLM-5.3-Flash",
    "openai/gpt-oss-120b",
]


@st.cache_resource(show_spinner="Loading EmbeddingGemma (first run downloads ~1.2 GB)...")
def get_embedder():
    return rag.load_embedder()


def files_fingerprint(files: list[tuple[str, bytes]]) -> str:
    h = hashlib.sha256()
    for name, data in files:
        h.update(name.encode() + hashlib.sha256(data).digest())
    return h.hexdigest()


def render_sources(sources: list[dict]) -> None:
    with st.expander(f"Retrieved context · {len(sources)} chunks"):
        for n, s in enumerate(sources, start=1):
            where = f"{s['source']} · page {s['page']}" if s["page"] else s["source"]
            st.markdown(f"**[{n}] {where}** · similarity `{s['score']:.3f}`")
            st.caption(s["text"][:600] + ("…" if len(s["text"]) > 600 else ""))


st.set_page_config(page_title="EmbeddingGemma RAG", page_icon=str(GEMMA_LOGO), layout="wide")

st.session_state.setdefault("messages", [])
st.session_state.setdefault("chunks", [])
st.session_state.setdefault("index", None)
st.session_state.setdefault("fingerprint", "")

# Header
col1, col2 = st.columns([4, 1])
with col1:
    gemma_base64 = base64.b64encode(GEMMA_LOGO.read_bytes()).decode()
    st.markdown(
        f"""
        <div style="display: flex; align-items: center; gap: 10px;">
            <h1 style="margin: 0;">
                RAG with EmbeddingGemma
                <img src="data:image/png;base64,{gemma_base64}"
                     style="height: 40px; margin: 0; vertical-align: middle;">
                and Nebius
            </h1>
        </div>
        """,
        unsafe_allow_html=True,
    )
with col2:
    if st.button("🗑️ Clear Chat"):
        st.session_state.messages = []
        st.rerun()

st.caption("Embeddings by EmbeddingGemma (runs locally) · Generation by Nebius Token Factory")

# Sidebar
with st.sidebar:
    st.image(str(NEBIUS_LOGO), width=150)

    # The server's key stays on the server: it is never put in a widget, which would send it to the browser.
    api_key = os.getenv("NEBIUS_API_KEY", "")
    if api_key:
        st.caption("Using NEBIUS_API_KEY from .env")
    else:
        api_key = st.text_input(
            "Nebius API Key",
            type="password",
            help="Create a key at tokenfactory.nebius.com",
        )
    model = st.selectbox("Generative Model", MODELS, index=0)

    st.divider()

    st.subheader("Retrieval")
    dim = st.select_slider(
        "Embedding dimensions",
        options=sorted(rag.EMBEDDING_DIMS),
        value=768,
        help="EmbeddingGemma supports Matryoshka truncation: smaller vectors, "
        "faster search, nearly the same quality.",
    )
    top_k = st.slider("Chunks to retrieve", 1, 10, 4)

    st.divider()

    st.subheader("Upload documents")
    uploads = st.file_uploader(
        "Choose PDF, TXT, or MD files",
        type=["pdf", "txt", "md"],
        accept_multiple_files=True,
    )

    if uploads:
        files = [(f.name, f.getvalue()) for f in uploads]
        fingerprint = files_fingerprint(files)
        if fingerprint != st.session_state.fingerprint:
            try:
                embedder = get_embedder()
                with st.spinner("Chunking and embedding with EmbeddingGemma..."):
                    start = time.perf_counter()
                    chunks = rag.chunk_files(files)
                    if not chunks:
                        st.error("No extractable text found in these files.")
                        st.stop()
                    st.session_state.index = rag.embed_documents(embedder, chunks)
                    st.session_state.chunks = chunks
                    st.session_state.fingerprint = fingerprint
                    st.session_state.index_seconds = time.perf_counter() - start
            except Exception as e:
                st.error(f"Error: {e}")
                st.stop()
        st.success(
            f"✓ Indexed {len(st.session_state.chunks)} chunks from {len(uploads)} "
            f"file(s) in {st.session_state.index_seconds:.1f}s"
        )

        first_pdf = next((f for f in uploads if f.name.lower().endswith(".pdf")), None)
        if first_pdf:
            st.subheader("PDF Preview")
            preview = base64.b64encode(first_pdf.getvalue()).decode("utf-8")
            st.markdown(
                f'<iframe src="data:application/pdf;base64,{preview}" '
                'width="100%" height="500" type="application/pdf"></iframe>',
                unsafe_allow_html=True,
            )
    else:
        st.session_state.chunks = []
        st.session_state.index = None
        st.session_state.fingerprint = ""

if not st.session_state.messages and st.session_state.index is None:
    st.markdown(
        """
        ### Chat with your documents

        Upload PDFs or text files from the sidebar. Each document is split into chunks and
        embedded **on your machine** with Google's
        [EmbeddingGemma](https://huggingface.co/google/embeddinggemma-300m), a 308M-parameter
        embedding model. Your question is matched against those chunks, and the best ones are
        sent to a **Nebius Token Factory** model that writes a cited answer.

        Try changing the embedding dimensions in the sidebar. EmbeddingGemma's Matryoshka
        vectors keep working at 128 dims.
        """
    )

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message.get("sources"):
            render_sources(message["sources"])

if prompt := st.chat_input("Ask about your documents..."):
    if st.session_state.index is None:
        st.error("Please upload a document first")
        st.stop()
    if not api_key:
        st.error("Please add your Nebius API key in the sidebar")
        st.stop()

    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        try:
            chunks = st.session_state.chunks
            hits = rag.search(get_embedder(), st.session_state.index, prompt, top_k, dim)
            sources = [
                {
                    "source": chunks[i].source,
                    "page": chunks[i].page,
                    "text": chunks[i].text,
                    "score": score,
                }
                for i, score in hits
            ]
            history = [
                {"role": m["role"], "content": m["content"]} for m in st.session_state.messages
            ]
            answer = st.write_stream(
                rag.stream_answer(
                    api_key, model, prompt, rag.build_context(chunks, hits), history
                )
            )
            render_sources(sources)
        except Exception as e:
            st.error(f"Error: {e}")
            st.stop()

    st.session_state.messages.append({"role": "user", "content": prompt})
    st.session_state.messages.append(
        {"role": "assistant", "content": answer, "sources": sources}
    )
