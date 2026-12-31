# HydraDB Graph Memory Agent

> A project assistant that writes what it learns into a local typed graph and answers by walking those relations.

The script plays two sessions of the same assistant. On Monday it writes three notes from a planning call. On Thursday it writes two more. One Thursday note says the billing service blocks the checkout release. The Monday notes already said Maya owns the billing service. The question at the end, "Who owns the thing that blocks the checkout release?", needs both facts.

Nothing here sends memory to a hosted memory service. The graph runs in one HydraDB container on this machine and stays in the Docker volume across restarts. HydraDB is source-available under the Elastic License 2.0. It speaks a subset of OpenCypher over Neo4j Bolt. The queries in this example stay inside the subset that version 0.5.0 accepts.

When `NEBIUS_API_KEY` is set, a model on Nebius Token Factory turns each note into entities and relations, and phrases the final answer from the rows the walk returned. Without that key the script loads a fixed extraction and skips both model calls.

## 🚀 Features

- **Typed memory**: entities and five relation types (`WORKS_ON`, `OWNS`, `DEPENDS_ON`, `BLOCKS`, `DECIDED`) written with `MERGE`, so a second run does not duplicate edges.
- **Two sessions, one graph**: Monday and Thursday notes land in the same database. The last question uses one fact from each day.
- **Fixed queries**: lookup, outgoing hops, and incoming neighbours are parameterised statements. The model never sends Cypher.
- **Local container**: Bolt on `127.0.0.1:7687`. `--reset` deletes only the example's node ids.
- **Runs without a model key**: the walk still runs from the fixture extraction, and the script says the model step was not run.

## 🛠️ Tech Stack

- **Python**: 3.10 or newer
- **HydraDB**: source-available graph database, Elastic License 2.0, image `ghcr.io/hydra-db/hydradb:latest` (0.5.0 or later). Local node, Bolt 5.x via the Neo4j Python driver
- **Nebius Token Factory**: model access through the OpenAI-compatible API, for extraction and the final wording
- **Rich**: tables in the terminal
- **python-dotenv**: environment loading

## Workflow

```text
Session 1 (Monday)     extract note    entities and relations
                           |
                       UNWIND MERGE    nodes by integer id, then one MERGE per relation type
                           |
Session 2 (Thursday)   same writes     a BLOCKS edge that points at a Monday node
                           |
Question               lookup          checkout release by normalised name
                           |
                       incoming BLOCKS then incoming OWNS
                           |
                       model call      optional; answers only from those rows
```

Node ids are a blake2b hash of the lowercased, stripped name, masked to 63 bits. The caller supplies the id. HydraDB uses `id` as the upsert key.

The walk is two separate one-hop reads, not one variable-length pattern. On 0.5.0 a variable-length incoming pattern did not return the expected nodes, so incoming neighbours are a single directed hop. Outgoing `related` still has fixed `*1..1`, `*1..2`, and `*1..3` statements, and the hop count is a literal in the string. `*1..$hops` is rejected by the server.

Writes are auto-commit `session.run(...).consume()`. This driver session does not open an explicit transaction. HydraDB's Bolt server does not run Bolt transactions.

Other limits this example does not cross:

- `RETURN` projects `id`, `name`, and `kind` only. No `RETURN n`, no `RETURN *`.
- No `CONTAINS`, `IN`, `IS NULL`, `ENDS WITH`, fulltext, vector indexes, or constraints.
- One relationship type per statement, chosen from the five names above. Model text is never pasted into the query. On 0.5.0 an `UNWIND` relationship `MERGE` has to carry `id: row.rel_id`, so each edge gets a stable hash of its type and endpoint ids. The endpoints also need the `Entity` label in that `MATCH`.
- Node batches are at most 1024 rows.
- `--reset` is `UNWIND $rows AS row MATCH (n {id: row.id}) DETACH DELETE n` for the example ids only. If that statement is rejected, the script deletes one id at a time. It does not run `MATCH (n) DETACH DELETE n`.

## 📦 Getting Started

### Prerequisites

- Python 3.10 or newer
- [Docker](https://docs.docker.com/get-docker/)
- [uv](https://github.com/astral-sh/uv) or pip
- A local HydraDB node (commands below)
- Optional: a [Nebius Token Factory](https://tokenfactory.nebius.com) API key, for the model steps

### Run HydraDB

From an empty working directory (the volume is `$PWD/.hydradb`, so do not run this inside the git checkout unless you mean to):

```bash
mkdir -p .hydradb/store
printf '%s\n' 'local-development-token-32-bytes' > .hydradb/auth-token
chmod 600 .hydradb/auth-token

docker run -d --name hydradb \
  -p 127.0.0.1:7687:7687 -p 127.0.0.1:8443:8443 -p 127.0.0.1:9090:9090 \
  -v "$PWD/.hydradb/store:/data" \
  -v "$PWD/.hydradb/auth-token:/run/secrets/auth-token:ro" \
  -e CLOUD_PROVIDER=local -e LOCAL_PATH=/data \
  -e GRAPH_NAMESPACE=default -e GRAPH_ID=default \
  -e GRAPH_CELL_ID=cell-0 -e GRAPH_CELLS=cell-0 -e GRAPH_NODE_ID=node-0 \
  -e GRAPH_ADVERTISED_BOLT_ADDR=127.0.0.1:7687 \
  -e GRAPH_BOLT_NODE_ADDRESSES=node-0=127.0.0.1:7687 \
  -e GRAPH_AUTH_TOKEN_FILE=/run/secrets/auth-token -e GRAPH_ALLOW_PLAINTEXT=true \
  ghcr.io/hydra-db/hydradb:latest

curl -fsS http://127.0.0.1:9090/readyz && echo READY
```

On Linux the container runs as uid 10001. If the node exits with `Permission denied`, hand it the mounts and start again:

```bash
sudo chown -R 10001:10001 .hydradb/store .hydradb/auth-token
```

The flags match the "Run with Docker" section of the [HydraDB README](https://github.com/hydra-db/hydradb). Bolt clients use any non-empty username and the token as the password. This script uses the username `hydradb`.

### Environment Variables

Copy `.env.example` to `.env`:

```env
NEBIUS_API_KEY="your_nebius_api_key_here"
NEBIUS_MODEL="Qwen/Qwen3-30B-A3B-Instruct-2507"
HYDRADB_URI="bolt://127.0.0.1:7687"
HYDRADB_TOKEN="local-development-token-32-bytes"
HYDRADB_DATABASE="default"
```

`HYDRADB_TOKEN` has to be the token file you mounted. The value above matches the Docker command. `NEBIUS_MODEL` is optional.

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Arindam200/awesome-ai-apps.git
   cd awesome-ai-apps/memory_agents/hydradb_graph_memory_agent
   ```

2. **Create and activate a virtual environment:**

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows, use: .venv\Scripts\activate
   ```

3. **Install dependencies:**

   - **Using `uv` (recommended):**

     ```bash
     uv sync
     ```

   - **Using `pip`:**

     ```bash
     pip install -e ".[dev]"
     ```

## ⚙️ Usage

Start the container, then:

```bash
python main.py
```

The first run writes the Monday and Thursday notes and prints the walk for the question. A later run merges the same ids and edges. To delete those nodes and write them again:

```bash
python main.py --reset
```

`--reset` only deletes the example's ids. Other graphs in the same database are left alone.

Unit tests mock the Bolt session and the model client:

```bash
python -m pytest tests
```

## 📂 Project Structure

```text
hydradb_graph_memory_agent/
├── .env.example             # Environment variable template
├── graph_store.py           # Id hashing, Cypher, Bolt session calls
├── main.py                  # Monday and Thursday sessions, then the question
├── pyproject.toml           # Dependencies
├── tests/
│   └── test_graph_store.py  # Hashing, batching, whitelist, query text
└── README.md                # This file
```

There is no screenshot in this folder. The README checklist item for a GIF stays open until someone captures a real run.

## 🤝 Contributing

Open a pull request. The guidelines are in
[CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md).

## 📄 License

This example is licensed under the MIT License, see the [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE) file for details.

HydraDB itself is source-available under the Elastic License 2.0: [hydra-db/hydradb](https://github.com/hydra-db/hydradb).

## 🙏 Acknowledgments

- [HydraDB](https://github.com/hydra-db/hydradb) for the local graph database.
- [Nebius Token Factory](https://tokenfactory.nebius.com) for model access.
- [Rich](https://github.com/Textualize/rich) for the terminal output.
