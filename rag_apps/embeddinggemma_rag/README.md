# RAG with EmbeddingGemma and Nebius

> Chat with your PDFs and text files. Retrieval runs on your machine with Google's EmbeddingGemma, and a [Nebius Token Factory](https://dub.sh/nebius) model writes the cited answer.

Documents are split into chunks and embedded locally with [EmbeddingGemma](https://huggingface.co/google/embeddinggemma-300m), a 308M-parameter embedding model that runs on a laptop CPU or Apple Silicon. The vectors stay in memory as a NumPy matrix, so there is no vector database to set up. The best-matching chunks go to a Token Factory model, which answers with inline `[n]` citations you can expand to see the source text.

## 🚀 Features

- **Local embeddings**: EmbeddingGemma embeds every chunk on your machine. Only the retrieved chunks and your question are sent to the LLM
- **Matryoshka dimensions**: EmbeddingGemma's vectors can be truncated from 768 to 512, 256 or 128 dimensions. Move the slider and compare retrieval quality and similarity scores
- **Proper EmbeddingGemma prompts**: documents and queries are encoded with the model's own `title: none | text:` and `task: search result | query:` prompts
- **Cited, streaming answers**: the answer streams in with `[n]` citations, and every reply shows the retrieved chunks with their file, page and similarity score
- **PDF, TXT and Markdown**: upload several files at once, with a preview of the first PDF
- **Pick the model**: Gemma 3 27B by default, or Qwen3 30B, DeepSeek V4.1 Flash, GLM-5.3 Flash and gpt-oss-120b

## 🛠️ Tech Stack

- **Python 3.10+**
- **[Streamlit](https://streamlit.io/)**: chat UI
- **[Sentence Transformers](https://sbert.net/)** with **[EmbeddingGemma](https://huggingface.co/google/embeddinggemma-300m)**: local embeddings
- **[Nebius Token Factory](https://dub.sh/nebius)**: answer generation through the OpenAI-compatible API
- **NumPy**: in-memory cosine search
- **pypdf**: PDF text extraction

## Workflow

```
PDF / TXT / MD ─► chunks (250 words, 50 overlap) ─► EmbeddingGemma (local, 768 dims)
                                                            │
question ─► EmbeddingGemma query prompt ─► cosine search over the first N dims (768/512/256/128)
                                                            │
                                         top-k chunks, numbered [1]..[k]
                                                            │
                                  Nebius Token Factory model ─► streamed answer with [n] citations
```

## 📦 Getting Started

### Prerequisites

- Python 3.10+
- [uv](https://github.com/astral-sh/uv) (recommended) or pip
- A [Nebius Token Factory](https://dub.sh/nebius) API key
- A [Hugging Face](https://huggingface.co/settings/tokens) read token, after you accept the EmbeddingGemma license on the [model page](https://huggingface.co/google/embeddinggemma-300m). The model is gated

### Environment Variables

```bash
cp .env.example .env
```

```env
NEBIUS_API_KEY="your_nebius_api_key"
HF_TOKEN="your_huggingface_token"

# Optional: use a different embedding model
# EMBEDDING_MODEL="google/embeddinggemma-300m"
```

If you'd rather skip the Hugging Face license step, set `EMBEDDING_MODEL="unsloth/embeddinggemma-300m"`, an ungated community re-upload of EmbeddingGemma that needs no `HF_TOKEN`.

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Arindam200/awesome-ai-apps.git
   cd awesome-ai-apps/rag_apps/embeddinggemma_rag
   ```

2. **Install dependencies:**

   ```bash
   uv sync
   ```

   or with pip:

   ```bash
   python -m venv .venv && source .venv/bin/activate
   pip install -e .
   ```

## ⚙️ Usage

```bash
uv run streamlit run app.py
```

1. The app uses `NEBIUS_API_KEY` from `.env` (it never sends that key to the browser). Without one, paste a key in the sidebar.
2. Upload one or more PDF, TXT or Markdown files. The first run downloads EmbeddingGemma (about 1.2 GB), then indexing takes a few seconds.
3. Ask a question, for example "How long is the warranty, and what does it cover?"
4. Expand **Retrieved context** under the answer to see which chunks were used and how similar they were.
5. Drop **Embedding dimensions** to 256 or 128 and ask again. Retrieval usually still finds the same chunks with a quarter of the vector size.

## 📂 Project Structure

```
embeddinggemma_rag/
├── app.py              # Streamlit chat UI
├── rag.py              # chunking, EmbeddingGemma embeddings, cosine search, Token Factory answers
├── assets/             # logos
├── .streamlit/         # theme
├── pyproject.toml
└── .env.example
```

## 🔧 Technical Details

- **Embeddings**: `encode_document` and `encode_query` from Sentence Transformers apply EmbeddingGemma's retrieval prompts. Documents are embedded once at 768 dimensions. Smaller sizes are sliced at query time and re-normalized, which is how Matryoshka embeddings are meant to be used.
- **Search**: a single matrix product over normalized vectors (cosine similarity). That is fast enough for a few thousand chunks. For larger collections, swap in a vector database.
- **Generation**: the OpenAI Python SDK pointed at `https://api.tokenfactory.nebius.com/v1/`. Reasoning models get a low `reasoning_effort` (`none` for DeepSeek V4.1 Flash) so the answer starts streaming quickly. The last six chat turns are sent along for follow-up questions.

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request. See the [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md) for more details.

## 📄 License

This project is licensed under the MIT License. See the [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE) file for details.

## 🙏 Acknowledgments

- [Google DeepMind](https://huggingface.co/google/embeddinggemma-300m) for EmbeddingGemma
- [Nebius Token Factory](https://dub.sh/nebius) for inference
