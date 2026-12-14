# LiveKit + Gemini Realtime Voice Agent

> A real-time voice assistant that connects Google Gemini's Live API to a LiveKit room — talk to Gemini with ultra-low latency, directly in your browser or any LiveKit-compatible client.

This quick-start project wires together **LiveKit Agents** and **Google Gemini's multimodal live (realtime) model** so you can hold a natural voice conversation with a Gemini-powered assistant in just a few lines of Python.

## 🚀 Features

- **Real-time voice conversation**: Sub-second, streaming audio exchange with Gemini using the `gemini-3.8-live` realtime model
- **LiveKit-native transport**: Runs inside a LiveKit room — works with any LiveKit-compatible frontend, mobile app, or the LiveKit Agent Console
- **Pluggable voice**: Powered by the `Zephyr` voice by default; swap for any Gemini-supported voice in a single line
- **Minimal boilerplate**: The entire agent fits in one `main.py` — easy to extend with tools, guardrails, or additional logic
- **Auto-reconnect & room lifecycle**: LiveKit Agents framework handles participant joining/leaving, reconnections, and graceful shutdown

## 🛠️ Tech Stack

- **Python 3.11+**: Core programming language
- **LiveKit Agents** (`livekit-agents[google]~=1.9`): Agent framework and WebRTC transport
- **Google Gemini Live API** (`google-genai>=1.16.0`): Multimodal realtime language model
- **LiveKit Cloud / Self-hosted**: Managed media server for the WebRTC room
- **python-dotenv**: Environment variable management

## How It Works

```
User microphone
      │
      ▼
 LiveKit Room  ──►  LiveKit Agent (Python)
                          │
                          ▼
               Google Gemini Realtime API
               (gemini-3.8-live)
                          │
                          ▼
               Synthesized audio response
                          │
                          ▼
                 LiveKit Room  ──►  User speaker
```

1. A participant joins a LiveKit room (via the Agent Console or your own frontend) and the agent is dispatched to it.
2. The LiveKit Agent framework invokes the `entrypoint` function and creates an `AgentSession`.
3. Audio is streamed in real time to Gemini's Live API, which returns streamed audio back.
4. The agent plays the response back into the room as the participant hears it.

As soon as it joins, the agent speaks first (`session.generate_reply()`), greeting the user the way `INSTRUCTIONS` says. Edit `INSTRUCTIONS` to change its personality and its greeting, for example to welcome the audience at your own event.

## 📦 Getting Started

### Prerequisites

- Python 3.11 or higher
- [uv](https://github.com/astral-sh/uv) (recommended) or pip
- API keys for:
  - [LiveKit Cloud](https://cloud.livekit.io) (or a self-hosted LiveKit server) — for `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET`
  - [Google AI Studio](https://aistudio.google.com/apikey) — for `GOOGLE_API_KEY`

### Environment Variables

Copy `.env.example` to `.env` and fill in what you need (`cp .env.example .env`). For console mode with Gemini, only `GOOGLE_API_KEY` is required:

```env
LIVEKIT_URL=wss://<your-livekit-project>.livekit.cloud
LIVEKIT_API_KEY=<your-livekit-api-key>
LIVEKIT_API_SECRET=<your-livekit-api-secret>
GOOGLE_API_KEY=<your-google-ai-studio-api-key>
```


### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Arindam200/awesome-ai-apps.git
   cd awesome-ai-apps/voice_agents/livekit_gemini_agents
   ```

2. **Create and activate a virtual environment:**

   ```bash
   python -m venv .venv
   source .venv/bin/activate   # Windows: .venv\Scripts\activate
   ```

3. **Install dependencies:**

   Using `uv` (recommended):
   ```bash
   uv sync
   ```

   Using `pip`:
   ```bash
   pip install -e .
   ```

## ⚙️ Usage

### Quickest test: talk to it in your terminal

[Console mode](https://docs.livekit.io/agents/server/startup-modes.md#console-mode) runs the agent on your machine and uses your microphone and speakers directly, without connecting to LiveKit. Only `GOOGLE_API_KEY` is needed for this:

```bash
uv run python main.py console
```

LiveKit is moving console mode into its CLI as `lk agent console`. With `livekit-agents` 1.9 (pinned here), both commands work.

### Run it with LiveKit

Start the agent in development mode (auto-reload):

```bash
uv run python main.py dev
```

The agent registers as `gemini-voice-agent` and uses [explicit dispatch](https://docs.livekit.io/agents/server/agent-dispatch/#explicit), so it only joins a room when it is dispatched. In a second terminal, use the [LiveKit CLI](https://docs.livekit.io/reference/cli/) to create a token with the dispatch built in and open the LiveKit Agent Console in your browser:

```bash
lk token create \
  --room gemini-agent \
  --identity me \
  --agent gemini-voice-agent \
  --join \
  --open console
```

For production, use `uv run python main.py start` instead of `dev`.

## 🔁 Same agent, pipeline version (STT → LLM → TTS)

`pipeline_agent.py` is the same file as `main.py` with one block swapped. Instead of one speech-to-speech model, the `AgentSession` gets three models plus voice activity detection:

```python
# main.py: one model hears, thinks and talks
session = AgentSession(
    llm=google.realtime.RealtimeModel(model=REALTIME_MODEL, voice=VOICE)
)

# pipeline_agent.py: ears -> brain -> mouth
session = AgentSession(
    stt=sarvam.STT(model="saaras:v4", language=LANGUAGE),                    # ears
    llm=openai.LLM.with_nebius(model=LLM_MODEL, base_url=NEBIUS_BASE_URL),   # brain
    tts=sarvam.TTS(model="bulbul:v3", speaker="shubh", target_language_code=LANGUAGE),  # mouth
    vad=silero.VAD.load(),                                                   # when you start/stop talking
)
```

It needs `SARVAM_API_KEY` ([Sarvam](https://indus.sarvam.ai/key-management)) and `NEBIUS_API_KEY` ([Nebius Token Factory](https://tokenfactory.nebius.com/project/api-keys)) in `.env`, then:

```bash
uv run python pipeline_agent.py console
```

Set `LANGUAGE = "hi-IN"` (or `bn-IN`, `ta-IN`, ...) to talk to it in an Indian language: Sarvam covers 22 Indian languages plus English.

Without LiveKit keys, console mode logs a couple of warnings about LiveKit's turn detector and interruption detector. They're harmless: the agent falls back to a local model.

## 📂 Project Structure

```
livekit_gemini_agents/
├── main.py          # Gemini Live agent (speech-to-speech)
├── pipeline_agent.py  # The same agent as an STT -> LLM -> TTS pipeline (Sarvam + Nebius)
├── .env.example     # The keys each file needs
├── pyproject.toml   # Project metadata and dependencies
├── .env             # Environment variables (never commit this)
└── README.md        # This file
```

## Customization

| What to change | Where |
|---|---|
| System prompt / personality | `INSTRUCTIONS` constant in `main.py` |
| Gemini model | `REALTIME_MODEL` constant in `main.py` |
| Voice | `VOICE` constant in `main.py` (e.g., `"Puck"`, `"Charon"`, `"Kore"`) |
| Add tools | Override methods on `VoiceAgent` or pass `tools=` to `AgentSession` |

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request. See [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md) for details.

## 📄 License

This project is licensed under the MIT License — see the [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE) file for details.

## 🙏 Acknowledgments

- [LiveKit Agents](https://docs.livekit.io/agents/) for the real-time agent framework
- [Google Gemini Live API](https://ai.google.dev/gemini-api/docs/live) for the multimodal realtime model
