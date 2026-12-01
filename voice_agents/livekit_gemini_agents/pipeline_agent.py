"""The same voice agent as main.py, built as a pipeline instead of one speech-to-speech model.

main.py:            AgentSession(llm=Gemini Live)              one model hears, thinks and talks
pipeline_agent.py:  AgentSession(stt=..., llm=..., tts=...)    ears -> brain -> mouth, three models

Everything else in the file is the same. Run it the same way:
    uv run python pipeline_agent.py console
"""

import logging

from dotenv import load_dotenv
from livekit import agents, rtc
from livekit.agents import AgentServer, AgentSession, Agent
from livekit.plugins import openai, sarvam, silero

load_dotenv()

logger = logging.getLogger(__name__)

LLM_MODEL = "Qwen/Qwen3-30B-A3B-Instruct-2507"  # a fast, non-thinking model on Nebius Token Factory
NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
LANGUAGE = "en-IN"  # try "hi-IN", "bn-IN", "ta-IN"... Sarvam covers 22 Indian languages + English

INSTRUCTIONS = """You are a helpful voice assistant.
Start every session by greeting the user in one short sentence and inviting them to ask you anything.
After that, be concise, friendly, and conversational.
Your replies are spoken aloud, so never use emojis, markdown or lists."""


class VoiceAgent(Agent):
    def __init__(self) -> None:
        super().__init__(instructions=INSTRUCTIONS)

server = AgentServer()

@server.rtc_session(agent_name="pipeline-voice-agent")
async def entrypoint(ctx: agents.JobContext):
    session = AgentSession(
        stt=sarvam.STT(model="saaras:v4", language=LANGUAGE),  # ears: speech -> text
        llm=openai.LLM.with_nebius(model=LLM_MODEL, base_url=NEBIUS_BASE_URL),  # brain
        tts=sarvam.TTS(model="bulbul:v3", speaker="shubh", target_language_code=LANGUAGE),  # mouth
        vad=silero.VAD.load(),  # notices when you start and stop talking
    )

    await session.start(
        room=ctx.room,
        agent=VoiceAgent(),
    )
    await session.generate_reply()  # speak first: the greeting from INSTRUCTIONS

if __name__ == "__main__":
    agents.cli.run_app(server)
