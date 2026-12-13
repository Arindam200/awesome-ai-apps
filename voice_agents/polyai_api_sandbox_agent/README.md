# Voice API & Webhook Sandbox Agent with PolyAI Dialog-RSN-1

> Talk to your API. Say *"Test checkout with an expired token and an empty cart, and tell me the latency"*, and the agent sends the real requests and tells you what came back.

Built on [PolyAI Dialog-RSN-1](https://docs.poly.ai/dialog-rsn-1/overview) and [LiveKit Agents](https://docs.livekit.io/agents/). It comes with a small shop API (products, orders, webhooks) and a web page where you call the agent and watch every request live.

## 🚀 Run it

**You need:** Python 3.10+, [uv](https://docs.astral.sh/uv/), and two free accounts:

| Key | Where to get it |
|---|---|
| `POLY_API_KEY` (required) | [studio.poly.ai](https://studio.poly.ai) → **API Keys** → create a key. It's shown once, so copy it |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | [cloud.livekit.io](https://cloud.livekit.io) → create a project → **Settings → API Keys** |

**1. Install and add your keys**

```bash
git clone https://github.com/Arindam200/awesome-ai-apps.git
cd awesome-ai-apps/voice_agents/polyai_api_sandbox_agent
uv sync
cp .env.example .env    # paste your 4 keys into .env
```

**2. Start the API and the web page** (terminal 1)

```bash
uv run uvicorn sandbox_api.app:app --port 8000
```

**3. Start the voice agent** (terminal 2)

```bash
uv run agent.py dev
```

**4. Open http://localhost:8000, press Start call and talk.**

The server answers only to `localhost`, `127.0.0.1` and `::1`, and refuses changes sent by other websites. Serving it under another name, such as a container or a LAN address? Start it with `SANDBOX_ALLOWED_HOSTS=that-name` set.

Keep both terminals running while you talk.

## 🗣️ Things to say

Press **Reset** on the page first, so the data matches this table. Say them in order.

| Say | What happens |
|---|---|
| "What's sold out right now?" | The Baseball Cap and the Gel Pen Set |
| "Test checkout with an expired token and an empty cart, and tell me the latency." | Two requests: `401` and `422`, with the time for each |
| "Place an order for two mugs." | `201` and the new order id |
| "Send a payment succeeded webhook for that order, then replay it." | `200` (the order is now paid), then `409`: already processed |
| "Now try checkout with the coupon SPRING25." | Finds the planted bug: `500` |
| "Cancel order ten oh two and tell me what happened to the stock." | Cancelled, and the stock goes back up |
| "Send a webhook with a forged signature." | `401 bad_signature` |
| "How fast is product search? Measure it ten times." | Median and p95 latency |
| "Shuffle the data." | New stock, prices and orders |

## 🔌 Use your own API

Add these to `.env`, then restart both terminals:

```env
TARGET_BASE_URL=https://staging.example.com
OPENAPI_SPEC=https://staging.example.com/openapi.json   # a URL, or a local .json / .yaml file
TEST_TOKEN_VALID=your-test-token
TEST_TOKEN_EXPIRED=an-expired-token
```

The web page then shows your API's endpoints instead of the shop's.

Good to know:

- **Use staging, never production.** Requests are real, so a checkout test makes a real order.
- `PUT`, `PATCH` and `DELETE` are blocked on your API unless you add `ALLOW_WRITES=true`.
- Supported: OpenAPI 3 specs, JSON bodies and `Authorization: Bearer` tokens.
- Testing your own webhook receiver? Also set `WEBHOOK_URL`, `WEBHOOK_SECRET` and `WEBHOOK_SIGNATURE_HEADER` (see `.env.example`).

## 💻 No browser? Talk from the terminal

Skip step 3 and run one of these instead. They only need `POLY_API_KEY`:

```bash
uv run agent.py console           # talk with your mic and speakers
uv run agent.py console --text    # or type
```

Keep terminal 1 running: the web page still shows the requests live.

## ⚙️ How it works

```
 you speak ──► LiveKit ──► Dialog-RSN-1 ──(tool call)──► tester/ ──HTTP──► your API
 you hear  ◄── LiveKit ◄──────┘  hears you, picks a tool,      └──► web page (live log)
                                 writes and speaks the reply
```

Dialog-RSN-1 hears your voice, decides when you've finished, calls a tool and speaks the answer, all in one model. There's no separate speech-to-text, LLM or text-to-speech. It plugs into LiveKit through the OpenAI plugin (see `providers.py`):

```python
import os

from livekit.agents import AgentSession
from livekit.plugins import openai

session = AgentSession(
    llm=openai.realtime.RealtimeModel(
        base_url="wss://api.studio.poly.ai/v1",
        api_key=os.environ["POLY_API_KEY"],
        model="dialog-rsn-1",
    ),
)
```

The agent's six tools live in `agent.py`: `list_endpoints`, `describe_endpoint`, `run_test_plan`, `measure_latency`, `send_webhook` and `sandbox_data`.

## 🧪 Check it works

```bash
uv run python scripts/check_polyai.py   # is my PolyAI key working? (30 seconds)
uv run pytest                           # unit tests, no keys needed
```

## 📂 Project structure

```
polyai_api_sandbox_agent/
├── agent.py          # the voice agent and its six tools
├── providers.py      # Dialog-RSN-1 setup
├── tester/           # reads the OpenAPI spec, sends and times requests
├── sandbox_api/      # the shop API and the web page
├── scripts/          # key check, typed test run, scripted voice call
└── tests/
```

## 📄 License

MIT. See [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE). Contributions are welcome: see [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md).
