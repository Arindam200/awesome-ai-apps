# Restaurant Reservation Voice Agent with PolyAI Dialog-RSN-1

> Call Ava, the host at a small restaurant. She books, moves and cancels tables, offers other times when you ask for one that's full, and answers questions about the menu, parking and opening hours.

A starter voice agent built on [PolyAI Dialog-RSN-1](https://docs.poly.ai/dialog-rsn-1/overview) and [LiveKit Agents](https://docs.livekit.io/agents/). The whole agent is one Python file of about 150 lines. Bookings are saved to a JSON file, so you don't need to set up a database.

```text
CALLER: Hi, can I get a table for four this Friday at 7:30?
  tool > check_availability({"date": "2026-12-11", "time": "19:30", "party_size": 4})
AVA   : Sorry, 7:30 is fully booked, but I have 6 PM, 8:30 PM or 8:45 PM. Would any of those work?
CALLER: 8:30 works. It's under Jordan.
AVA   : Great. Does anyone have allergies, or is it a special occasion?
CALLER: It's my mom's birthday.
  tool > book_table({"name": "Jordan", "date": "2026-12-11", "time": "20:30", "party_size": 4, "notes": "mom's birthday"})
AVA   : You're booked for Friday at 8:30 PM. Your booking number is 1 2 9 1.
```

## ✨ What you'll learn

- How to connect PolyAI Dialog-RSN-1 to LiveKit in a few lines
- How to give a voice agent tools (check, book, find, change, cancel)
- How to write instructions for the phone: short answers, times read out naturally, no made-up information
- How to test the agent by typing, before you ever pick up a mic

## 🚀 Run it in 5 minutes

**You need:** Python 3.10+ and [uv](https://docs.astral.sh/uv/getting-started/installation/).

| Key | Where to get it | Needed for |
|---|---|---|
| `POLY_API_KEY` | [studio.poly.ai](https://studio.poly.ai) → **API Keys** → create a key (it's shown once, so copy it) | Everything |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | [cloud.livekit.io](https://cloud.livekit.io) → your project → **Settings → API Keys** | Talking in the browser (step 4b) |

**1. Clone and install**

```bash
git clone https://github.com/Arindam200/awesome-ai-apps.git
cd awesome-ai-apps/voice_agents/polyai_reservation_agent
uv sync
```

**2. Add your keys**

```bash
cp .env.example .env    # then paste your keys into .env
```

**3. Check your PolyAI key** (30 seconds, no mic needed)

```bash
uv run python scripts/check_polyai.py
```

You should see a tool call and a reply, ending with `Your PolyAI key works.`

**4a. Talk to Ava from your terminal** (only needs `POLY_API_KEY`, Recommended)

```bash
uv run agent.py console           # talk with your mic and speakers
uv run agent.py console --text    # or type
```

**4b. Or talk to her in the browser**

```bash
uv run agent.py dev
```

Then open the [LiveKit Agents Playground](https://agents-playground.livekit.io), connect to your LiveKit project, and start talking. Ava joins the room and answers.

## 🗣️ Things to try

The demo starts with a few bookings already in place, so these all work on a fresh install:

| Say | What happens |
|---|---|
| "A table for four this Friday at 7:30." | Friday evening is busy, so Ava offers the closest free times |
| "Can I book for Monday?" | Closed on Mondays, so she suggests another day |
| "Do you have vegan food? Where do I park?" | Answered from the restaurant's facts, no tool needed |
| "I have a booking under Rivera. Can you cancel it?" | She finds it by name, reads it back and asks before cancelling |
| "Move booking 4 8 2 1 to 8:30." | Changes the time if a table is free |
| "Can I bring a group of 12?" | Over the limit of 8, so she gives the events email |

Every booking is saved to `data/bookings.json`. Open it while you talk to watch it change. Delete it to start over.

Several calls can book at the same time. Each tool call locks the file (`data/bookings.lock`), reads the latest bookings, and saves before it lets go, so two callers never get the same table.

## ⚙️ How it works

```text
 you speak ──► LiveKit ──► Dialog-RSN-1 ──(tool call)──► restaurant.py ──► data/bookings.json
 you hear  ◄── LiveKit ◄────────┘
                  hears you, decides you've finished, picks a tool, speaks the reply
```

Dialog-RSN-1 is a speech-to-speech model: one model hears the caller, calls tools and speaks the answer. You don't need separate speech-to-text, LLM and text-to-speech services. It uses the OpenAI Realtime protocol, so LiveKit's OpenAI plugin connects to it with a URL and a key:

```python
import os

from livekit.agents import AgentSession
from livekit.plugins import openai

session = AgentSession(
    llm=openai.realtime.RealtimeModel(
        base_url="wss://api.studio.poly.ai/v1",
        api_key=os.environ["POLY_API_KEY"],
        model="dialog-rsn-1",
    )
)
```

The full version, with one fix you need (see [Troubleshooting](#-troubleshooting)), is in `polyai.py`.

A tool is an `async` method with the `@function_tool` decorator. The model reads the docstring to decide when to call it:

```python
@function_tool
async def check_availability(self, context: RunContext, date: str, time: str, party_size: int) -> str:
    """Check if a table is free. Returns nearby free times when it isn't.

    Args:
        date: The day, as YYYY-MM-DD.
        time: The start time, as 24-hour HH:MM, e.g. 19:30.
        party_size: Number of people, including the caller.
    """
    return await _run(self.restaurant.check_availability, date, time, party_size)
```

Three design choices worth copying:

- **The model handles language and the code handles rules.** Ava turns "this Friday at half seven" into `2026-12-11` and `19:30`, and `restaurant.py` decides whether that slot is free. The instructions include today's date and the next seven days, so she gets "this Friday" right.
- **Tools return sentences, not JSON.** For example, `"Fully booked. Free that day: 6 PM, 8:30 PM."` A voice model can repeat that almost word for word.
- **Slow work runs off the voice loop.** `_run` calls each `restaurant.py` method with `asyncio.to_thread`, so waiting on the bookings file never makes Ava stutter.

## 🛠️ Make it yours

| Change | Where |
|---|---|
| Restaurant name, hours, tables, facts | `data/restaurant.json` |
| Ava's personality and rules | `INSTRUCTIONS` in `agent.py` |
| Starting bookings | `data/bookings.sample.json` |
| Her voice | Set `POLY_VOICE_ID` in `.env` (a Cartesia voice id) |
| Your real booking system | Replace the methods in `restaurant.py`. The agent only calls them |

**Add a tool** by writing one more method on `ReservationAgent`, for example a waitlist:

```python
@function_tool
async def join_waitlist(self, context: RunContext, name: str, date: str, party_size: int) -> str:
    """Add the caller to the waitlist when the time they want is full.

    Args:
        name: The caller's name.
        date: The day, as YYYY-MM-DD.
        party_size: Number of people.
    """
    return f"{name} is on the waitlist for {date}. We'll call if a table opens up."
```

Keep these Dialog-RSN-1 limits in mind as you grow it:

- **One tool call per turn.** Design tools so each one does a complete step.
- **32k tokens of context.** Plenty for instructions and a long call, but don't paste a whole menu PDF in.
- **1,024 output tokens per reply.** More than enough for a phone call.

## 🧪 Test without talking

```bash
uv run pytest                          # booking rules, no keys needed
uv run python scripts/text_check.py    # a typed 5-turn call through the real agent
uv run python scripts/text_check.py "Do you have high chairs?"   # your own lines
```

`text_check.py` prints every tool call and result, so it's the fastest way to see what the agent did after you change the instructions. It uses a throwaway copy of the bookings, so it never changes `data/bookings.json`.

## 🧯 Troubleshooting

| Problem | Fix |
|---|---|
| `HTTP 403` when connecting | PolyAI only accepts connections that offer ALPN `http/1.1`. `polyai.py` already sets this up. If you write your own connection, pass an `http_session` that sets it, the same way `polyai.py` does |
| `HTTP 401` | Wrong key, or a key from `studio.us.poly.ai`. For US keys, add `DIALOG_REALTIME_URL=wss://api.us.poly.ai/v1` to `.env` |
| `HTTP 402` | No balance left on your PolyAI account |
| Ava joins but you hear nothing in the Playground | Allow microphone access in the browser and check the room shows an agent participant |
| "Today" is wrong | Ava uses your computer's clock and time zone |

## 📂 Project structure

```text
polyai_reservation_agent/
├── agent.py               # Ava: instructions and five tools
├── polyai.py              # connects LiveKit to Dialog-RSN-1
├── restaurant.py          # booking rules and storage (no voice code)
├── data/
│   ├── restaurant.json        # hours, tables, facts
│   └── bookings.sample.json   # starting bookings
├── scripts/
│   ├── check_polyai.py    # is my key working?
│   └── text_check.py      # typed test call
├── tests/
│   └── test_restaurant.py
├── .env.example
└── pyproject.toml
```

## 📚 Learn more

- [Dialog-RSN-1 overview](https://docs.poly.ai/dialog-rsn-1/overview)
- [LiveKit Agents docs](https://docs.livekit.io/agents/)
- [Tools in LiveKit Agents](https://docs.livekit.io/agents/build/tools/)

## 📄 License

MIT. See [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE). Contributions are welcome: see [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md).
