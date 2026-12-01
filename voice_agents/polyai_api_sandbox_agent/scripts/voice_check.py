"""A scripted voice caller: joins a LiveKit room, speaks test requests at the agent as real
audio, and prints the call transcript. No microphone needed.

    uv run agent.py dev                       # terminal 1
    uv run python scripts/voice_check.py      # terminal 2

The caller's lines are synthesized with LiveKit Inference TTS, then sent as microphone audio,
so this exercises the full voice path: hearing, turn-taking, tool calls and the spoken reply.
Pattern adapted from PolyAI's dialog-rsn-1-livekit sample caller.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
import wave
from pathlib import Path

import aiohttp
import numpy as np
from dotenv import load_dotenv
from livekit import api, rtc
from livekit.agents import inference

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

RATE = 48_000
FRAME = RATE // 100  # 10 ms
START = time.monotonic()
LINES = [
    (
        "Test the checkout endpoint with an expired token and an empty cart, "
        "and tell me the latency."
    ),
    "Now try checkout with the coupon code SPRING25.",
]


def log(line: str) -> None:
    print(f"[{time.monotonic() - START:5.1f}s] {line}", flush=True)


async def synthesize(http: aiohttp.ClientSession, text: str) -> np.ndarray:
    tts = inference.TTS("cartesia/sonic-3", http_session=http)
    frames = [ev.frame async for ev in tts.synthesize(text)]
    audio = rtc.combine_audio_frames(frames)
    pcm = np.frombuffer(audio.data, dtype=np.int16)
    positions = np.arange(0, len(pcm), audio.sample_rate / RATE)
    return np.interp(positions, np.arange(len(pcm)), pcm).astype(np.int16)


class Caller:
    def __init__(self) -> None:
        self.room = rtc.Room()
        self.mic = rtc.AudioSource(RATE, 1)
        self.agent_audio: list[bytes] = []
        self.last_loud = 0.0
        self.tasks: set[asyncio.Task] = set()
        self.room.on("track_subscribed", self._on_track)
        self.room.register_text_stream_handler(
            "lk.transcription", lambda reader, who: self._spawn(self._on_text(reader, who))
        )

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def _on_track(self, track: rtc.Track, _pub, _participant) -> None:
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            self._spawn(self._record(track))

    async def _record(self, track: rtc.Track) -> None:
        async for event in rtc.AudioStream(track, sample_rate=RATE, num_channels=1):
            data = event.frame.data.tobytes()
            self.agent_audio.append(data)
            if np.abs(np.frombuffer(data, dtype=np.int16)).max() > 300:
                self.last_loud = time.monotonic()

    async def _on_text(self, reader: rtc.TextStreamReader, who: str) -> None:
        text = await reader.read_all()
        if (reader.info.attributes or {}).get("lk.transcription_final") == "true":
            log(f"{'caller' if who == 'caller' else 'agent '}: {text}")

    async def speak(self, pcm: np.ndarray) -> None:
        for i in range(0, len(pcm), FRAME):
            chunk = np.pad(pcm[i : i + FRAME], (0, max(0, FRAME - len(pcm[i : i + FRAME]))))
            await self.mic.capture_frame(rtc.AudioFrame(chunk.tobytes(), RATE, 1, FRAME))

    async def pause(self, seconds: float) -> None:
        await self.speak(np.zeros(int(RATE * seconds), dtype=np.int16))

    def agent_state(self) -> str:
        for participant in self.room.remote_participants.values():
            if state := participant.attributes.get("lk.agent.state"):
                return state
        return ""

    async def until_agent_finishes(self, timeout: float = 45) -> None:
        """Send silence until the agent has spoken and is back to listening."""
        since = time.monotonic()
        while self.last_loud <= since and time.monotonic() - since < timeout:
            await self.pause(0.1)
        while (
            self.agent_state() != "listening" or time.monotonic() - self.last_loud < 0.6
        ) and time.monotonic() - since < timeout:
            await self.pause(0.1)


async def main(lines: list[str]) -> None:
    room_name = f"api-sandbox-check-{int(time.time())}"
    token = (
        api.AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
        .with_identity("caller")
        .with_grants(api.VideoGrants(room_join=True, room=room_name))
        .to_jwt()
    )

    async with aiohttp.ClientSession() as http:
        audio = [await synthesize(http, line) for line in lines]

    caller = Caller()
    await caller.room.connect(os.environ["LIVEKIT_URL"], token)
    track = rtc.LocalAudioTrack.create_audio_track("microphone", caller.mic)
    await caller.room.local_participant.publish_track(
        track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
    )
    log(f"joined {room_name}, waiting for the agent's greeting")

    await caller.until_agent_finishes()
    if not caller.last_loud:
        log("the agent never spoke. Is `uv run agent.py dev` running?")
        await caller.room.disconnect()
        return
    for pcm in audio:
        await caller.speak(pcm)
        await caller.until_agent_finishes()

    await caller.pause(1)
    await caller.room.disconnect()
    with wave.open("call.wav", "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(b"".join(caller.agent_audio))
    log("saved the agent's side of the call to call.wav")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or LINES))
