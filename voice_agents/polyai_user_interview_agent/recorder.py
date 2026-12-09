"""Save each call to its own folder: the audio, the transcript and the insights.

    calls/2026-12-09_14-32-05/
    ├── call.wav          stereo: the participant on the left, the interviewer on the right
    ├── transcript.md     who said what, with the time into the call
    └── insights.json     what the interview found (written by Dialog-RSN-1)

No Pipecat imports here, so you can reuse it with any voice stack.
"""

from __future__ import annotations

import json
import wave
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

CALLS_DIR = Path(__file__).parent / "calls"


@dataclass
class Line:
    started: datetime  # when the speaker started this turn (UTC)
    speaker: str
    text: str
    interrupted: bool = False


class CallRecorder:
    def __init__(self, calls_dir: Path = CALLS_DIR) -> None:
        self.started = datetime.now(UTC)
        local = self.started.astimezone()
        self.folder = calls_dir / local.strftime("%Y-%m-%d_%H-%M-%S")
        self.folder.mkdir(parents=True, exist_ok=True)
        self.lines: list[Line] = []
        self.insights: dict | None = None

    # ---- during the call -------------------------------------------------------------

    def add_line(
        self, speaker: str, text: str, started: str | None = None, interrupted: bool = False
    ) -> None:
        """Add one turn. `started` is Pipecat's ISO timestamp for when the turn began.

        Pipecat reports a participant's turn only once Maya starts answering, so lines can
        arrive out of order. Keeping the start time lets the transcript put them back.
        """
        text = text.strip()
        if text:
            when = datetime.fromisoformat(started) if started else datetime.now(UTC)
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            self.lines.append(Line(when, speaker, text, interrupted))

    def ordered_lines(self) -> list[Line]:
        return sorted(self.lines, key=lambda line: line.started)

    def save_insights(self, insights: dict, source: str) -> Path:
        self.insights = insights
        return write_insights(self.folder, insights, source)

    # ---- after the call --------------------------------------------------------------

    def save_audio(self, audio: bytes, sample_rate: int, channels: int) -> Path:
        path = self.folder / "call.wav"
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(channels)
            wav.setsampwidth(2)  # 16-bit PCM
            wav.setframerate(sample_rate)
            wav.writeframes(audio)
        return path

    def transcript_text(self) -> str:
        """The plain conversation, one line per turn. Used for the fallback summary too."""
        return "\n".join(f"{line.speaker}: {line.text}" for line in self.ordered_lines())

    def save_transcript(self) -> Path:
        out = [f"# Interview, {self.started.astimezone():%B %d, %Y at %H:%M}", ""]
        for line in self.ordered_lines():
            seconds = max(0, int((line.started - self.started).total_seconds()))
            cut = " *(cut off)*" if line.interrupted else ""
            out.append(
                f"**[{seconds // 60:02d}:{seconds % 60:02d}] {line.speaker}:** {line.text}{cut}"
            )
            out.append("")
        path = self.folder / "transcript.md"
        path.write_text("\n".join(out), "utf-8")
        return path

    def participant_spoke(self) -> bool:
        return any(line.speaker == "Participant" for line in self.lines)


def write_insights(folder: Path, insights: dict, source: str) -> Path:
    """Write insights.json. `source` says who wrote it: the live call or the fallback."""
    path = folder / "insights.json"
    data = {**insights, "written_by": source}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
    return path
