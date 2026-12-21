import logging

from dotenv import load_dotenv
from livekit import agents, rtc
from livekit.agents import AgentServer, AgentSession, Agent
from livekit.plugins import google

load_dotenv()

logger = logging.getLogger(__name__)

REALTIME_MODEL = "gemini-3.8-live"
VOICE = "Zephyr"

INSTRUCTIONS = """You are a helpful voice assistant powered by Gemini.
Start every session by greeting the user in one short sentence and inviting them to ask you anything.
After that, be concise, friendly, and conversational."""


class VoiceAgent(Agent):
    def __init__(self) -> None:
        super().__init__(instructions=INSTRUCTIONS)

server = AgentServer()

@server.rtc_session(agent_name="gemini-voice-agent")
async def entrypoint(ctx: agents.JobContext):
    session = AgentSession(
        llm=google.realtime.RealtimeModel(
            model=REALTIME_MODEL,
            voice=VOICE,
            api_version="v1alpha",  # the Gemini Live endpoint that accepts AI Studio keys today
        )
    )

    await session.start(
        room=ctx.room,
        agent=VoiceAgent(),
    )
    await session.generate_reply()  # speak first: the greeting from INSTRUCTIONS

if __name__ == "__main__":
    agents.cli.run_app(server)
