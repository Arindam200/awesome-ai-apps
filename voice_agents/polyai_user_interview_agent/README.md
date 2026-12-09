# Voice User Interviews with PolyAI Dialog-RSN-1 and Pipecat

> An AI researcher named Maya interviews people by voice, follows up on what they say, and leaves you a recording, a transcript and a short insights file after every call.

Built on [PolyAI Dialog-RSN-1](https://docs.poly.ai/dialog-rsn-1/overview) and [Pipecat](https://docs.pipecat.ai/). It runs on your laptop and you talk to it in the browser. The only key you need is your PolyAI key.

This recipe shows how to **capture a voice call**: record both sides, build a clean transcript, and get structured notes when the call ends. The interview is the example. The recorder works with any Pipecat bot.

Want to run it right away? Jump to [**⚡ Quickstart**](#-quickstart) — or [**🎧 hear a real call**](#-hear-a-real-call-before-you-run-anything) first.

## 🎧 Hear a real call

The [`assets/`](assets) folder has one real test call, exactly as the bot saved it:

| File | What's in it |
|---|---|
| [`call.wav`](assets/call.wav) | The 2-minute recording. The participant is on the left, Maya is on the right. GitHub doesn't play audio in the page, so click **View raw** to download and play it |
| [`transcript.md`](assets/transcript.md) | Every turn, with its time into the call |
| [`insights.json`](assets/insights.json) | What Maya learned |

In this call, the participant hung up before the last question. That's why `insights.json` says `"written_by": "transcript (after the call)"`: the early hang-up fallback wrote it from the transcript.

## 📁 What you get after every call

```text
calls/2026-12-09_12-20-19_a1b2c3/   # date, time and a short id, so no two calls share a folder
├── call.wav          # stereo recording: participant on the left, Maya on the right
├── transcript.md     # every turn, with its time into the call
└── insights.json     # what Maya learned
```

From a real test run:

```markdown
**[00:17] Participant:** I'm a backend developer at a small fintech startup. I mostly use Cursor...
**[00:25] Maya:** Got it. Can you tell me about the last time an AI assistant really saved you time?
**[00:38] Maya:** What did you do then? *(cut off)*
**[00:39] Participant:** Last week it wrote all the database migration scripts for our Postgres upgrade.
```

```json
{
  "summary": "A backend developer at a small fintech startup uses Cursor and sometimes Claude...",
  "pain_points": ["It keeps inventing config options for our payment SDK that don't exist..."],
  "wishes": ["I wish it actually read our internal docs, so it stopped guessing about our own APIs."],
  "best_quote": "I wish it actually read our internal docs, so it stopped guessing about our own APIs.",
  "sentiment": "mixed",
  "how_they_sounded": "Clear, direct, and slightly frustrated about the payment SDK issues.",
  "written_by": "interviewer (live)"
}
```

In live insights (`"written_by": "interviewer (live)"`), `how_they_sounded` comes from the voice itself. Dialog-RSN-1 hears the audio directly, not a transcript of it, so it can tell when someone sounds frustrated.

If the participant hangs up before Maya wraps up, the insights are written from the transcript instead (`"written_by": "transcript (after the call)"`). Text has no tone of voice, so `how_they_sounded` is then `"unknown (transcript only)"`.

## ⚡ Quickstart

**You need:** Python 3.11+, [uv](https://docs.astral.sh/uv/getting-started/installation/), a microphone, and a PolyAI key from [studio.poly.ai](https://studio.poly.ai) → **API Keys** (it's shown once, so copy it).

```bash
git clone https://github.com/Arindam200/awesome-ai-apps.git
cd awesome-ai-apps/voice_agents/polyai_user_interview_agent
uv sync
cp .env.example .env        # paste your POLY_API_KEY
uv run bot.py
```

1. Open **http://localhost:7860/client** and press **Connect**.
2. Allow the microphone. Maya introduces herself and asks the first question.
3. Answer five short questions. She thanks you and hangs up.
4. Open the newest folder in `calls/`.

You can also hang up early by closing the tab. The recording and transcript are still saved, and the insights are written from the transcript a few seconds later.

## 🧩 How the pieces fit

```text
                    ┌──────────────── Pipecat pipeline ────────────────┐
 browser mic ──►  input ─► user turns ─► Dialog-RSN-1 ─► output ─► recorder ─► assistant turns  ──► browser speaker
                    └───────┬──────────────────┬──────────────────┬────────────────┬───────────┘
                            │                  │                  │                │
                     participant's words   wrap_up_interview   call.wav       Maya's words
                            └──────────────────┴──► calls/<date-time>/ ◄──────────┘
```

| File | What it does |
|---|---|
| `bot.py` | Builds the pipeline, the `wrap_up_interview` tool and the events that feed the recorder |
| `recorder.py` | Writes `call.wav`, `transcript.md` and `insights.json`. No Pipecat code, so you can reuse it anywhere |
| `insights.py` | Defines the insights fields, and writes them from a transcript when a call ends early |
| `polyai.py` | Connects Pipecat to Dialog-RSN-1 |
| `study.md` | The interview guide Maya follows |

There are three things to learn from `bot.py`.

**1. Recording is one step in the pipeline.** Pipecat's `AudioBufferProcessor` sits after `transport.output()`, so it gets both the audio coming in and the audio going out:

```python
audio = AudioBufferProcessor(num_channels=2)  # 2 = caller left, bot right

@audio.event_handler("on_audio_data")
async def on_audio_data(buffer, pcm, sample_rate, num_channels):
    recorder.save_audio(pcm, sample_rate, num_channels)
```

It hands over the audio when the call ends, whichever side hangs up. Recording starts when the browser connects, and the transcript times count from that same moment, so `[01:30]` in `transcript.md` is 1:30 into `call.wav`.

**2. The transcript comes from two events.** In realtime mode, Pipecat finalizes what the participant said only when Maya starts to answer. So lines can arrive out of order. Each event carries the time its turn *started*, and `recorder.py` sorts by that:

```python
@user_aggregator.event_handler("on_user_turn_message_added")
async def on_participant_line(aggregator, message):
    recorder.add_line("Participant", message.content, message.timestamp)

@assistant_aggregator.event_handler("on_assistant_turn_stopped")
async def on_maya_line(aggregator, message):
    recorder.add_line("Maya", message.content, message.timestamp, message.interrupted)
```

**3. A tool call is a clean way to get structured output from a voice model.** Instead of asking for JSON in the reply, Maya calls `wrap_up_interview` with each field as an argument. The arguments are valid JSON that matches the field list in `insights.py`. Once she has said goodbye, the bot hangs up by itself. A small `GoodbyeWatcher` step in the pipeline makes sure it waits for the goodbye that comes *after* the tool result, not a sentence she started before calling it.

## ✏️ Interview about anything

Edit `study.md`. It's plain Markdown with a goal, your questions and when to stop, and Maya reads it at the start of every call. Some ideas:

- **Product feedback:** "What almost made you cancel last month?"
- **Onboarding check-ins:** "What was confusing in your first week?"
- **Event follow-ups:** "Which talk will you actually use at work?"

To capture different notes, change `INSIGHTS_FIELDS` in `insights.py`. Both the live tool and the early-hang-up fallback use it.

## 🔁 Reuse the recorder in your own bot

Copy `recorder.py`, then follow what `bot.py` does:

1. **Before the pipeline runs:** create the recorder with `recorder = CallRecorder()`. Add an `AudioBufferProcessor` after `transport.output()` and the two transcript events from [How the pieces fit](#-how-the-pieces-fit).
2. **When the client connects:** call `await audio.start_recording()`, then `recorder.start()`, so transcript times line up with the recording.
3. **During the call:** save insights with `recorder.save_insights(insights, source=...)`. In this bot, the insights are the arguments of the `wrap_up_interview` tool call.
4. **After the call** (in a `finally` block): call `recorder.save_transcript()`. If no insights were saved because the call ended early, run `summarize_transcript(recorder.transcript_text())` and save the result with `recorder.save_insights`.

Your bot keeps its own model, tools and prompt.

## 🧪 Checks

```bash
uv run pytest                                   # recorder tests, no key needed
uv run insights.py calls/<call folder>           # write insights from the transcript
uv run insights.py calls/<call folder> --replace # ...and overwrite an existing insights.json
```

The second command is also a quick way to check your PolyAI key: it sends a transcript to Dialog-RSN-1 and prints the insights. Try it on the sample with `uv run insights.py assets`.

If the folder already has an `insights.json`, it's kept: the new insights are only printed. Add `--replace` to overwrite it. Be careful with live insights, because the transcript-only version loses `how_they_sounded`.

## 🧯 Troubleshooting

| Problem | Fix |
|---|---|
| `server rejected WebSocket connection: HTTP 403` | PolyAI only accepts connections that offer ALPN `http/1.1`. Pipecat doesn't do this by itself, so `polyai.py` adds it when it's imported. Keep the `from polyai import ...` line in `bot.py` |
| `HTTP 401` | Wrong key, or a key from `studio.us.poly.ai`. For US keys, add `DIALOG_REALTIME_URL=wss://api.us.poly.ai/v1/realtime` to `.env` |
| Maya talks over you when you pause | Dialog-RSN-1 decides when your turn has ended. Short pauses mid-thought can count as the end. The transcript marks her cut-off turns |
| No `insights.json` after an early hang-up | The call is still saved. Run `uv run insights.py calls/<call folder>` |
| `UnicodeEncodeError` at startup on Windows | Happens only when output goes to a file. Run `set PYTHONUTF8=1` first |

## 📂 Project structure

```text
polyai_user_interview_agent/
├── bot.py             # Pipecat pipeline, tool and transcript events
├── polyai.py          # Dialog-RSN-1 connection (with the ALPN fix)
├── recorder.py        # saves call.wav, transcript.md, insights.json
├── insights.py        # insights fields and the after-call fallback
├── study.md           # the interview guide
├── assets/            # a real sample call: call.wav, transcript.md, insights.json
├── tests/
│   └── test_recorder.py
├── .env.example
└── pyproject.toml
```

Recorded calls go to `calls/`, which is gitignored, so recordings never end up in your repo.

## 📚 Learn more

- [Dialog-RSN-1 in Pipecat](https://docs.pipecat.ai/api-reference/server/services/s2s/polyai)
- [Pipecat audio recording](https://docs.pipecat.ai/api-reference/server/utilities/audio/audio-buffer-processor)
- [Dialog-RSN-1 overview](https://docs.poly.ai/dialog-rsn-1/overview)

## 📄 License

MIT. See [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE). Contributions are welcome: see [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md).
