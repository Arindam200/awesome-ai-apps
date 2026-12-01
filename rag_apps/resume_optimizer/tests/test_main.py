import sys
import types
from pathlib import Path

from streamlit.testing.v1 import AppTest

PROJECT_DIR = Path(__file__).resolve().parents[1]
APP_PATH = PROJECT_DIR / "main.py"


def install_import_stubs(monkeypatch):
    package_names = {
        "llama_index",
        "llama_index.embeddings",
        "llama_index.llms",
    }
    module_names = [
        "llama_index",
        "llama_index.core",
        "llama_index.embeddings",
        "llama_index.embeddings.nebius",
        "llama_index.llms",
        "llama_index.llms.nebius",
        "dotenv",
        "PyPDF2",
    ]

    for name in module_names:
        module = types.ModuleType(name)
        if name in package_names:
            module.__path__ = []
        monkeypatch.setitem(sys.modules, name, module)

    class SimpleDirectoryReader:
        pass

    class Settings:
        pass

    class VectorStoreIndex:
        pass

    sys.modules["llama_index.core"].SimpleDirectoryReader = SimpleDirectoryReader
    sys.modules["llama_index.core"].Settings = Settings
    sys.modules["llama_index.core"].VectorStoreIndex = VectorStoreIndex
    sys.modules["llama_index.embeddings.nebius"].NebiusEmbedding = type(
        "NebiusEmbedding", (), {}
    )
    sys.modules["llama_index.llms.nebius"].NebiusLLM = type("NebiusLLM", (), {})
    sys.modules["dotenv"].load_dotenv = lambda *args, **kwargs: None
    sys.modules["PyPDF2"].PdfReader = type("PdfReader", (), {})


def make_app(monkeypatch):
    install_import_stubs(monkeypatch)
    monkeypatch.chdir(PROJECT_DIR)
    return AppTest.from_file(str(APP_PATH))


def subheaders(app):
    return [node.value for node in app.subheader]


def test_validation_error_preserves_previous_results(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "test-key")
    app = make_app(monkeypatch)
    app.session_state["docs_loaded"] = True
    app.session_state["messages"] = [
        {"role": "assistant", "content": "Previous optimization result"}
    ]
    app.run()

    app.button[0].click().run()

    assert "Please provide both job title and description" in [
        node.value for node in app.error
    ]
    assert "Optimization Results" in subheaders(app)
    assert "Previous optimization result" in [node.value for node in app.markdown]


def test_missing_api_key_does_not_cut_off_page(monkeypatch):
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    app = make_app(monkeypatch)
    app.run()

    assert "Missing Nebius API key" in [node.value for node in app.sidebar.error]

    app.file_uploader[0].set_value(
        ("resume.pdf", b"%PDF-1.4 test resume", "application/pdf")
    ).run()

    assert "Missing Nebius API key" in [node.value for node in app.sidebar.error]
    assert app.session_state["current_pdf"] is None
    assert app.session_state["temp_dir"] is None
    assert app.session_state["docs_loaded"] is False
    assert "Job Information" in subheaders(app)
    assert "Optimization Results" in subheaders(app)
    assert len(app.text_input) == 1
