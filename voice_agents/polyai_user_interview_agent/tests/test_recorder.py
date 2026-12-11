"""The recorder, tested without any keys or audio devices. Run: uv run pytest"""

import json
import wave
from datetime import UTC, datetime

from recorder import CallRecorder


def test_transcript_is_ordered_by_when_each_turn_started(tmp_path):
    rec = CallRecorder(tmp_path)
    # Pipecat reports the participant's turn late, after Maya's next turn has begun.
    rec.add_line("Maya", "What tools do you use?", "2026-12-09T10:00:01.000Z")
    rec.add_line("Maya", "And what slows you down?", "2026-12-09T10:00:09.000Z")
    rec.add_line("Participant", "Mostly Cursor.", "2026-12-09T10:00:04.000Z")
    speakers = [line.speaker for line in rec.ordered_lines()]
    assert speakers == ["Maya", "Participant", "Maya"]


def test_transcript_marks_cut_off_turns(tmp_path):
    rec = CallRecorder(tmp_path)
    rec.add_line("Maya", "So how do you", "2026-12-09T10:00:01Z", interrupted=True)
    text = rec.save_transcript().read_text(encoding="utf-8")
    assert "So how do you *(cut off)*" in text


def test_empty_lines_are_skipped(tmp_path):
    rec = CallRecorder(tmp_path)
    rec.add_line("Participant", "   ")
    assert not rec.participant_spoke()


def test_insights_record_who_wrote_them(tmp_path):
    rec = CallRecorder(tmp_path)
    path = rec.save_insights({"summary": "ok"}, source="interviewer (live)")
    assert json.loads(path.read_text(encoding="utf-8"))["written_by"] == "interviewer (live)"


def test_audio_is_saved_as_stereo_wav(tmp_path):
    rec = CallRecorder(tmp_path)
    path = rec.save_audio(b"\x00\x00" * 2 * 24000, sample_rate=24000, channels=2)
    with wave.open(str(path)) as wav:
        assert (wav.getnchannels(), wav.getframerate(), wav.getnframes()) == (2, 24000, 24000)


def test_plain_transcript_for_the_fallback_summary(tmp_path):
    rec = CallRecorder(tmp_path)
    rec.add_line("Participant", "Mostly Cursor.", "2026-12-09T10:00:04Z")
    rec.add_line("Maya", "What tools do you use?", "2026-12-09T10:00:01Z")
    assert rec.transcript_text() == "Maya: What tools do you use?\nParticipant: Mostly Cursor."


def test_calls_in_the_same_second_get_their_own_folders(tmp_path):
    first, second = CallRecorder(tmp_path), CallRecorder(tmp_path)
    assert first.folder != second.folder
    assert first.folder.is_dir() and second.folder.is_dir()


def test_transcript_times_count_from_when_recording_started(tmp_path):
    rec = CallRecorder(tmp_path)
    rec.recording_started = datetime(2026, 12, 9, 10, 0, 8, tzinfo=UTC)  # 8 s to connect
    rec.add_line("Maya", "Hi, I'm Maya.", "2026-12-09T10:00:10Z")
    text = rec.save_transcript().read_text(encoding="utf-8")
    assert "**[00:02] Maya:** Hi, I'm Maya." in text
