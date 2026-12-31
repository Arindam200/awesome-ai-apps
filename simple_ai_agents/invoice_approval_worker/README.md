# Invoice approval worker

How few invoices could explain a 125-cent payment? Approve a search across invoices of 50 and 75 cents, then close the chat before the calculation starts. A separate worker finds the answer. The app can look it up when you return.

The invoices are synthetic. Run the chat offline with Pydantic AI’s `TestModel`, or [try the same approval with Nebius Token Factory](#use-nebius-token-factory). Both use the same local worker.

![Invoice approval worker demo](assets/demo.gif)

## 🚀 Features

- Approval tied to the exact invoice batch
- SQLite jobs that outlive the chat process
- A model that sees only the job state

## 🛠️ Tech Stack

- Python and SQLite
- Pydantic AI with `TestModel` or Qwen on Nebius Token Factory
- FastAPI in process with no open port

## Workflow

1. [The chat](main.py) calls a tool with no arguments. The app supplies the invoices and asks for a decision.
2. On approval, the app calls `POST /api/reports/{key}`. [FastAPI](worker/routes.py) checks the owner, request ID, batch and calculation revision before saving a pending job. A declined request skips the POST.
3. The [worker](worker/__main__.py) runs [the calculation](worker/calculation.py) and saves the result.
4. The app calls `GET /api/reports/{key}` for the same owner. The read checks the calculation revision and a digest of the saved input.

## 📦 Getting Started

### Prerequisites

- Linux or macOS with Bash or Zsh
- Python 3.11 to 3.14
- [uv](https://docs.astral.sh/uv/)
- A private, persistent home disk

### Environment Variables

The default chat needs no key. Only `ask --nebius` reads `NEBIUS_API_KEY`. Set it in the chat shell through your usual secret manager. The app reads the process environment. It leaves [`.env.example`](.env.example) and any `.env` file alone.

### Installation

Start at the root of a fresh repository copy. Setup may download Python and packages.

```sh
cd simple_ai_agents/invoice_approval_worker &&
uv sync --no-install-project --python 3.13
```

## ⚙️ Usage

Run every command from this folder and stop on any error. For setup, create a queue, save the printed path, and approve once.

```sh
DIR=$(mktemp -d "$HOME/invoice-worker.XXXXXX") &&
DB="$DIR/jobs.sqlite" &&
printf '%s\n' "$DB" &&
.venv/bin/python -EBS -m worker init "$DB" &&
.venv/bin/python -B main.py ask "$DB" approve
```

The chat reports `pending` and exits. You can close the terminal. In a fresh terminal, return to this directory. Replace the path below with the one you saved.

```sh
DB='/absolute/path/to/jobs.sqlite'
```

Read, run one job, then read again.

```sh
.venv/bin/python -B main.py read "$DB" &&
.venv/bin/python -EBS -m worker work "$DB" &&
.venv/bin/python -B main.py read "$DB"
```

Expect `pending`, `Saved a result.`, then `succeeded` with `"minimumInvoices": 2`.

The demo uses a fixed request ID. After `unconfirmed`, the job may already be saved. Use `read` with the original path. If you see `conflict`, check the original batch and code before taking any further action.

### Use Nebius Token Factory

Nebius may charge for this chat. It uses [Qwen3-30B-A3B-Instruct-2507](https://nebius.com/models/Qwen/Qwen3-30B-A3B-Instruct-2507) at `https://api.tokenfactory.nebius.com/v1`. The model gets a prompt, a tool with no arguments and the job state. The app keeps the invoice amounts, queue path and matching result local.

After [setting the key](https://docs.tokenfactory.nebius.com/quickstart), start with a fresh queue so the offline example stays intact. Run this from the project folder.

```sh
uv sync --no-install-project --python 3.13 --extra nebius &&
CHAT_DIR=$(mktemp -d "$HOME/invoice-chat.XXXXXX") &&
CHAT_DB="$CHAT_DIR/jobs.sqlite" &&
printf '%s\n' "$CHAT_DB" &&
.venv/bin/python -EBS -m worker init "$CHAT_DB" &&
.venv/bin/python -B main.py ask "$CHAT_DB" approve --nebius
```

The app saves a request only if the model asks for the tool and you approve the exact batch. If the chat drops out, the save might already have happened. Check the printed path before asking again.

```sh
.venv/bin/python -B main.py read "$CHAT_DB"
```

For `pending`, run the worker and check the result. These commands work in a fresh shell without the key. Set `CHAT_DB` to the printed path first.

```sh
.venv/bin/python -EBS -m worker work "$CHAT_DB" &&
.venv/bin/python -B main.py read "$CHAT_DB"
```

The last read should return the same two-invoice match. If the first read already shows `succeeded`, keep that result and skip the worker.

### Decline

Keep the first queue. Try a second one with a different path.

```sh
OTHER=$(mktemp -d "$HOME/invoice-worker.XXXXXX") &&
.venv/bin/python -EBS -m worker init "$OTHER/jobs.sqlite" &&
.venv/bin/python -B main.py ask "$OTHER/jobs.sqlite" reject
```

Expect `declined`. No job is saved.

### Limits

- The fixed owner and command-line approval stand in for sign-in and a review screen.
- App and worker share one SQLite file on one machine. Run one worker at a time.
- Each `work` command handles at most one job. A crash can interrupt a calculation, so keep it free of side effects.

### Tests

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

With the optional client installed, the tests simulate Nebius responses in memory. No test needs a key. The tests cover declines, lost replies, owner isolation, exact approval and accidental worker overlap. If a second process finishes the same job, the worker checks that both answers match and keeps the first one.

## 📂 Project Structure

```text
invoice_approval_worker/
  assets/demo.gif
  tests/test_invoice_chat.py
  tests/test_nebius.py
  worker/
    __init__.py
    __main__.py
    calculation.py
    jobs.py
    routes.py
  .env.example
  LICENSE
  README.md
  main.py
  pyproject.toml
```

## 🤝 Contributing

See the [contribution guide](../../CONTRIBUTING.md).

## 📄 License

The changes in this project use the [repository’s MIT license](../../LICENSE). The [original MIT notice](LICENSE) refers to the [source README](https://github.com/primitivesystemsdev/examples/blob/a6cc7652853db3cca9ee23b3c67d7ca8f1e1293a/README.md#license), which covers the Python example and its documentation.

## 🙏 Acknowledgments

The FastAPI routes, SQLite worker and tool are adapted from the [Primitive Systems invoice worker](https://github.com/primitivesystemsdev/examples/blob/a6cc7652853db3cca9ee23b3c67d7ca8f1e1293a/python/INVOICE-CHAT.md).
