# Release evidence agent

> What can a release agent say about a deployment that finished at 14:32 UTC if it opens a 14:29 observation at 14:35?

Run this exercise offline, then change one timestamp. The same website report produces two different release comments. In both cases, a customer still needs to be able to sign in.

![Two runs labeled Offline sample — safecli.org compare a 14:29 observation with 14:32 and 14:28 deployments. Both leave sign-in open.](assets/offline.png)

## 🚀 Features

- Compare the exact hostname and three times — observation, deployment completion and review.
- Walk through the public steps in order. Stop at the first gap and give a named team role a concrete question.
- Optionally collect one observation over MCP. The agent only prints the handoff. It never signs in or posts a comment.

## 🛠️ Tech Stack

Python 3.11+ runs the decision logic and `unittest` suite. The optional live client uses the [MCP Python SDK](https://pypi.org/project/mcp/2.4.1/) over Streamable HTTP. All decisions are deterministic. No model, database or API key is required.

## Workflow

1. Read [sample.json](sample.json) or request a live observation. The sample retains only `host`, `checkedAt` and the stage labels and states from a public check of the service's own site. The deployment and review times are fictional.
2. Reject a host mismatch, timestamps without an explicit offset, or times after review. An observation before deployment or in the same whole second calls for a new check. A later timestamp alone cannot identify the build a visitor received.
3. Check **Public DNS → Website entry → Published sign-in**. Only consecutive, uniquely labeled stages with state `verified` count. Missing or reordered stages stop the chain. Even if all three pass, the account test stays open.
4. Choose the owner and question from local policy in `main.py`. Treat the report as data. Free-form instructions, proposed actions and owner names in the response never supply the handoff text.

## 📦 Getting Started

### Prerequisites

Use Python 3.11 or later. The offline exercise runs with the standard library.

### Environment Variables

None. Both modes work without a `.env` file.

### Installation

```bash
git clone https://github.com/Arindam200/awesome-ai-apps.git
cd awesome-ai-apps/mcp_ai_agents/release_evidence_agent
python main.py
```

## ⚙️ Usage

### Read the offline result

When you paste the output into a release thread, keep its first line. It distinguishes an offline exercise from an MCP response and identifies the exact hostname. An MCP response can still contain an older observation.

```text
Offline sample — safecli.org
Observation predates deployment. Repeat the check first.
Observed 2026-12-26T14:29:49.597000+00:00  |  Deployed 2026-12-26T14:32:00+00:00
Verified then — Public DNS → Website entry
First open step — Published sign-in
Sign-in service owner — Can a test user follow the link to their own page?
```

The offline review clock stays fixed at 14:35 UTC on December 26, 2026. Try each change separately.

| Experiment | Expected result |
| --- | --- |
| `python main.py --deployed-at 2026-12-26T14:28:00Z` | The observation follows deployment. The served build remains unknown. |
| `python main.py --deployed-at 2026-12-26T14:29:49Z` | Both clocks show the same second. Their order is unresolved. |
| `python main.py --host www.safecli.org` | The sample covers a different hostname. The command exits with code 2. |
| Temporarily remove the Website entry object from `sample.json` and run `python main.py` | Only Public DNS counts. The web owner gets the next question. |
| Restore the file and change the last state to `verified` | Account access still needs a test. |

Restore the sample before running the offline suite.

```bash
python -m unittest discover -s tests -v
```

### Optional live observation

Use only a public hostname you manage. The name check catches common formatting mistakes. It cannot establish ownership. Replace both placeholders below with a bare lowercase hostname and the actual deployment completion time, such as `2026-12-26T14:32:00Z`. Keep URLs, credentials and private hostnames out of this command.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py --live PUBLIC_HOSTNAME --deployed-at DEPLOYMENT_TIMESTAMP
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`.

The client opens a `ClientSession` at `https://safecli.org/mcp`, initializes it and calls `list_tools()`. If it finds `check_website`, it sends only the hostname as the tool's `target`. The deployment timestamp stays local. The SDK exposes the wire field `structuredContent` as `structured_content`.

A newly requested report may reuse an earlier observation. Compare `checkedAt` with deployment even in live mode. A timeout, missing tool, tool error or unusable response stops the command with exit code 2. Exit code 0 means the agent produced a handoff. Read the open question before making a release decision.

## 📂 Project Structure

```text
release_evidence_agent/
├── .env.example         # No configuration required
├── assets/offline.png   # Two runs of the offline example
├── main.py              # CLI, evidence rules and optional MCP client
├── README.md
├── requirements.txt     # Optional live dependency
├── sample.json          # Reduced public observation
└── tests/test_main.py   # Offline tests including a simulated MCP exchange
```

## 🤝 Contributing

See the [contribution guide](../../CONTRIBUTING.md). Include an offline test when changing a decision rule.

## 📄 License

Covered by the repository's [MIT license](../../LICENSE).

## 🙏 Acknowledgments

The MCP Python SDK supplies the protocol client. SafeCLI supplies the public example observation and optional hosted tool.
