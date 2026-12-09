"""A voice user-research interviewer on PolyAI Dialog-RSN-1 and Pipecat.

It runs a short interview from study.md, then saves the call to calls/<date-time>/:
the stereo recording, a timestamped transcript and the insights it heard.

    uv run bot.py      # then open http://localhost:7860/client and press Connect
"""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from loguru import logger
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema
from pipecat.frames.frames import (
    EndFrame,
    Frame,
    FunctionCallResultFrame,
    LLMFullResponseStartFrame,
    LLMRunFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.audio.audio_buffer_processor import AudioBufferProcessor
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.runner.types import RunnerArguments
from pipecat.runner.utils import create_transport
from pipecat.services.llm_service import FunctionCallParams
from pipecat.services.openai.realtime.events import (
    AudioConfiguration,
    AudioInput,
    InputAudioTranscription,
    SemanticTurnDetection,
    SessionProperties,
)
from pipecat.transports.base_transport import BaseTransport, TransportParams
from pipecat.workers.runner import WorkerRunner

from insights import INSIGHTS_FIELDS, REQUIRED, TOOL_DESCRIPTION, TOOL_NAME, summarize_transcript
from polyai import dialog_rsn_1  # importing polyai also applies the ALPN fix
from recorder import CallRecorder

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env", override=True)

INSTRUCTIONS = """\
You are Maya, a friendly user researcher running a short voice interview.
Follow the study guide below. You lead the conversation; the participant answers.

How to interview:
- Start by saying who you are, that the call is recorded for research, and that it takes
  about five minutes. Then ask the first question.
- One question per turn. Keep your own turns short: the participant should talk most.
- Follow up when an answer is vague or interesting: ask for a concrete example.
- Never lead the witness. Don't suggest answers or agree with opinions.
- If they go off topic, thank them and steer back to the next question.
- If they only say "yes" or "no", ask for an example once. If they still don't say more,
  move on to the next question rather than asking the same one again.

Ending the call:
- When the guide says to wrap up, call wrap_up_interview with what you learned.
  Quote their words where you can. For how_they_sounded, describe their actual tone.
- After the tool result comes back, thank them in one sentence and say goodbye.

Study guide:
{study}
"""


# Ask Dialog-RSN-1 for a transcript of the participant's speech, and let it speak the replies
# itself (no separate TTS).
SESSION = SessionProperties(
    audio=AudioConfiguration(
        input=AudioInput(
            transcription=InputAudioTranscription(),
            turn_detection=SemanticTurnDetection(),
        )
    ),
    output_modalities=["audio"],
)


WRAP_UP_TOOL = FunctionSchema(
    name=TOOL_NAME,
    description=TOOL_DESCRIPTION,
    properties=INSIGHTS_FIELDS,
    required=REQUIRED,
)


class GoodbyeWatcher(FrameProcessor):
    """Spots Maya's goodbye: the first reply that starts after the wrap_up_interview result.

    It sits just before the assistant aggregator, so it sees frames in the order they were
    played. A sentence Maya started before calling the tool comes earlier in that order,
    so it never counts as the goodbye.
    """

    def __init__(self) -> None:
        super().__init__()
        self.tool_done = False
        self.saying_goodbye = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, FunctionCallResultFrame) and frame.function_name == TOOL_NAME:
            self.tool_done = True
        elif isinstance(frame, LLMFullResponseStartFrame) and self.tool_done:
            self.saying_goodbye = True
        await self.push_frame(frame, direction)


async def run_bot(transport: BaseTransport, runner_args: RunnerArguments) -> None:
    recorder = CallRecorder()
    study = (ROOT / "study.md").read_text(encoding="utf-8")
    llm = dialog_rsn_1(INSTRUCTIONS.format(study=study), SESSION)

    # The recorder: caller on the left channel, Maya on the right. It sits after the
    # output, so it hears both what came in and what went out.
    audio = AudioBufferProcessor(num_channels=2)

    context = LLMContext(
        [{"role": "developer", "content": "Begin the interview."}],
        ToolsSchema(standard_tools=[WRAP_UP_TOOL]),
    )
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(context)
    goodbye = GoodbyeWatcher()

    pipeline = Pipeline(
        [
            transport.input(),
            user_aggregator,
            llm,
            transport.output(),
            audio,
            goodbye,
            assistant_aggregator,
        ]
    )
    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(enable_metrics=True),
        idle_timeout_secs=runner_args.pipeline_idle_timeout_secs,
    )
    runner = WorkerRunner(handle_sigint=runner_args.handle_sigint)
    await runner.add_workers(worker)

    # ---- the tool: Maya hands over her notes, then says goodbye ---------------------

    async def wrap_up_interview(params: FunctionCallParams) -> None:
        path = recorder.save_insights(dict(params.arguments), source="interviewer (live)")
        logger.info(f"Insights saved to {path}")
        await params.result_callback("Saved. Now thank them in one sentence and say goodbye.")

    llm.register_function(TOOL_NAME, wrap_up_interview)

    # ---- the transcript: one line per finished turn ----------------------------------

    @user_aggregator.event_handler("on_user_turn_message_added")
    async def on_participant_line(aggregator, message) -> None:
        recorder.add_line("Participant", message.content, message.timestamp)

    @assistant_aggregator.event_handler("on_assistant_turn_stopped")
    async def on_maya_line(aggregator, message) -> None:
        recorder.add_line("Maya", message.content, message.timestamp, message.interrupted)
        if goodbye.saying_goodbye and message.content.strip():
            goodbye.saying_goodbye = goodbye.tool_done = False  # hang up only once
            await worker.queue_frames([EndFrame()])  # the goodbye has been spoken

    # ---- the recording -------------------------------------------------------------

    @audio.event_handler("on_audio_data")
    async def on_audio_data(buffer, pcm: bytes, sample_rate: int, num_channels: int) -> None:
        if pcm:
            logger.info(f"Recording saved to {recorder.save_audio(pcm, sample_rate, num_channels)}")

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client) -> None:
        await audio.start_recording()
        recorder.start()  # [00:00] in the transcript = the start of call.wav
        await worker.queue_frames([LLMRunFrame()])

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client) -> None:
        await runner.cancel()

    try:
        await runner.run()
    finally:
        await save_call(recorder)


async def save_call(recorder: CallRecorder) -> None:
    """Write the transcript, and the insights if the call ended before Maya wrapped up."""
    path = recorder.save_transcript()
    if recorder.insights is None and recorder.participant_spoke():
        logger.info("The call ended early: writing insights from the transcript")
        try:
            insights = await summarize_transcript(recorder.transcript_text())
            recorder.save_insights(insights, source="transcript (after the call)")
        except Exception as exc:  # noqa: BLE001 (the call is saved; a failed summary mustn't crash)
            logger.warning(f"Couldn't write insights: {exc}. Run: uv run insights.py {path.parent}")
    logger.info(f"Call saved to {recorder.folder}")


async def bot(runner_args: RunnerArguments) -> None:
    """Entry point for Pipecat's runner: one call per browser connection."""
    transport = await create_transport(
        runner_args,
        {"webrtc": lambda: TransportParams(audio_in_enabled=True, audio_out_enabled=True)},
    )
    await run_bot(transport, runner_args)


if __name__ == "__main__":
    from pipecat.runner.run import main

    main()
