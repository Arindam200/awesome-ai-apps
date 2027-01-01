"""Offline unit tests for the AI Workout Planner MCP Agent."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from main import build_parser, render_plan
from planner import (
    UnavailableSlot,
    build_weekly_plan,
    extract_payload,
    generate_coaching_brief,
    slug_from_exercise,
)
from rich.console import Console

SAMPLE_EXERCISES: dict[str, list[dict[str, Any]]] = {
    "Chest": [
        {
            "id": "89",
            "name": "Dumbbell Bench Press",
            "muscles": ["Chest"],
            "equipment": ["Dumbbell", "Bench"],
            "preview": "https://previews.movekit.com/exercises/dumbbell-bench-press/video.mp4",
            "url": "https://movekit.com/exercises/dumbbell-bench-press?utm_source=mcp",
        },
        {
            "id": "109",
            "name": "Dumbbell Incline Bench Press",
            "muscles": ["Chest"],
            "equipment": ["Dumbbell", "Bench"],
            "preview": "https://previews.movekit.com/exercises/dumbbell-incline-bench-press/video.mp4",
            "url": "https://movekit.com/exercises/dumbbell-incline-bench-press?utm_source=mcp",
        },
    ],
    "Shoulders": [
        {
            "id": "99",
            "name": "Dumbbell Lateral Raise",
            "muscles": ["Shoulders"],
            "equipment": ["Dumbbell"],
            "preview": "https://previews.movekit.com/exercises/dumbbell-lateral-raise/video.mp4",
            "url": "https://movekit.com/exercises/dumbbell-lateral-raise?utm_source=mcp",
        }
    ],
    "Triceps": [
        {
            "id": "274",
            "name": "Floor Press",
            "muscles": ["Chest", "Triceps"],
            "equipment": ["Dumbbell"],
            "preview": "https://previews.movekit.com/exercises/floor-press/video.mp4",
            "url": "https://movekit.com/exercises/floor-press?utm_source=mcp",
        }
    ],
    "Back": [
        {
            "id": "140",
            "name": "Dumbbell Single Arm Row",
            "muscles": ["Back"],
            "equipment": ["Dumbbell", "Bench"],
            "preview": "https://previews.movekit.com/exercises/dumbbell-single-arm-row/video.mp4",
            "url": "https://movekit.com/exercises/dumbbell-single-arm-row?utm_source=mcp",
        }
    ],
    "Biceps": [
        {
            "id": "155",
            "name": "Dumbbell Curl",
            "muscles": ["Biceps"],
            "equipment": ["Dumbbell"],
            "preview": "https://previews.movekit.com/exercises/dumbbell-curl/video.mp4",
            "url": "https://movekit.com/exercises/dumbbell-curl?utm_source=mcp",
        }
    ],
    "Core": [
        {
            "id": "472",
            "name": "Dumbbell Suitcase Carry",
            "muscles": ["Core"],
            "equipment": ["Dumbbell"],
            "preview": "https://previews.movekit.com/exercises/dumbbell-suitcase-carry/video.mp4",
            "url": "https://movekit.com/exercises/dumbbell-suitcase-carry?utm_source=mcp",
        }
    ],
    "Quadriceps": [
        {
            "id": "210",
            "name": "Dumbbell Goblet Squat",
            "muscles": ["Quadriceps", "Glutes"],
            "equipment": ["Dumbbell"],
            "preview": "https://previews.movekit.com/exercises/dumbbell-goblet-squat/video.mp4",
            "url": "https://movekit.com/exercises/dumbbell-goblet-squat?utm_source=mcp",
        }
    ],
    "Hamstrings": [
        {
            "id": "265",
            "name": "Dumbbell Deadlift",
            "muscles": ["Hamstrings", "Glutes"],
            "equipment": ["Dumbbell"],
            "preview": "https://previews.movekit.com/exercises/dumbbell-deadlift/video.mp4",
            "url": "https://movekit.com/exercises/dumbbell-deadlift?utm_source=mcp",
        }
    ],
    "Glutes": [
        {
            "id": "230",
            "name": "Dumbbell Bulgarian Split Squat",
            "muscles": ["Glutes", "Quadriceps"],
            "equipment": ["Dumbbell", "Box"],
            "preview": "https://previews.movekit.com/exercises/dumbbell-bulgarian-split-squat/video.mp4",
            "url": "https://movekit.com/exercises/dumbbell-bulgarian-split-squat?utm_source=mcp",
        }
    ],
}


class FakeCatalog:
    async def list_tool_names(self) -> list[str]:
        return [
            "search_exercises",
            "list_filters",
            "get_exercise_cues",
            "find_alternatives",
        ]

    async def list_filters(self) -> dict[str, Any]:
        return {
            "muscles": [{"name": m, "count": 20} for m in SAMPLE_EXERCISES],
            "equipment": [{"name": "Dumbbell", "count": 90}],
        }

    async def search_exercises(
        self, *, muscle: str, equipment: str | None = None, limit: int = 12
    ) -> list[dict[str, Any]]:
        return SAMPLE_EXERCISES.get(muscle, [])[:limit]

    async def get_exercise_cues(self, id_or_slug: str) -> dict[str, Any]:
        return {
            "slug": id_or_slug,
            "instructions": ["Plant your feet firmly.", "Control the lowering phase."],
            "commonMistakes": ["Flaring the elbows wide."],
        }

    async def find_alternatives(
        self,
        id_or_slug: str,
        *,
        exclude_slugs: list[str] | None = None,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        return [
            {
                "name": "Dumbbell Decline Bench Press",
                "equipment": ["Dumbbell", "Bench"],
                "preview": "https://previews.movekit.com/exercises/dumbbell-decline-bench-press/video.mp4",
            }
        ][:limit]


def test_build_weekly_plan_assembles_unique_days_and_spotlight() -> None:
    plan = asyncio.run(
        build_weekly_plan(
            FakeCatalog(),
            split="push-pull-legs",
            goal="hypertrophy",
            equipment="Dumbbell",
        )
    )
    assert len(plan.schedule) == 3
    slugs = [ex.slug for day in plan.schedule for ex in day.exercises]
    assert len(slugs) == 9
    assert len(set(slugs)) == 9
    assert all(not day.unavailable_muscles for day in plan.schedule)
    assert plan.spotlight is not None
    assert plan.spotlight.slug == "dumbbell-bench-press"
    assert len(plan.spotlight.instructions) == 2
    assert plan.spotlight.alternatives[0]["name"] == "Dumbbell Decline Bench Press"


def test_equipment_filter_preserves_filter_and_reports_unavailable_slots() -> None:
    calls: list[tuple[str, str | None]] = []

    class SparseEquipmentCatalog(FakeCatalog):
        async def search_exercises(
            self, *, muscle: str, equipment: str | None = None, limit: int = 12
        ) -> list[dict[str, Any]]:
            calls.append((muscle, equipment))
            if equipment == "Battle Ropes" and muscle == "Chest":
                return []
            return SAMPLE_EXERCISES.get(muscle, [])[:limit]

    plan = asyncio.run(
        build_weekly_plan(
            SparseEquipmentCatalog(),
            split="push-pull-legs",
            goal="hypertrophy",
            equipment="Battle Ropes",
        )
    )
    assert plan.equipment == "Battle Ropes"
    assert all(equip == "Battle Ropes" for _, equip in calls)
    push_day = plan.schedule[0]
    assert push_day.unavailable_muscles == ("Chest",)
    assert push_day.unavailable_slots == (
        UnavailableSlot(muscle="Chest", reason="no_match"),
    )
    assert all(ex.slug != "dumbbell-bench-press" for ex in push_day.exercises)

    console = Console(record=True, width=120)
    render_plan(console, plan, brief=None, brief_notice=None)
    rendered = console.export_text()
    assert "Unavailable for filter" in rendered
    assert "no matching exercise" in rendered


def test_duplicate_exhaustion_is_distinguished_from_filter_miss() -> None:
    plan = asyncio.run(
        build_weekly_plan(
            FakeCatalog(),
            split="full-body",
            goal="hypertrophy",
            equipment="Dumbbell",
        )
    )
    day3 = plan.schedule[2]
    assert day3.unavailable_muscles == ("Back",)
    assert day3.unavailable_slots == (
        UnavailableSlot(muscle="Back", reason="exhausted"),
    )

    console = Console(record=True, width=120)
    render_plan(console, plan, brief=None, brief_notice=None)
    rendered = console.export_text()
    assert "No unused exercise" in rendered
    assert "no unused match" in rendered
    assert "Unavailable for filter" not in rendered


def test_coaching_brief_skips_gracefully_without_key() -> None:
    plan = asyncio.run(build_weekly_plan(FakeCatalog(), split="push-pull-legs"))
    brief, notice = generate_coaching_brief(plan, api_key="")
    assert brief is None
    assert notice is not None
    assert "OPENAI_API_KEY" in notice


def test_coaching_brief_handles_api_error_without_traceback() -> None:
    class FailingOpenAI:
        def __init__(self) -> None:
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._fail))

        def _fail(self, **kwargs: Any) -> Any:
            raise RuntimeError("invalid api key")

    plan = asyncio.run(build_weekly_plan(FakeCatalog(), split="push-pull-legs"))
    brief, notice = generate_coaching_brief(
        plan, api_key="sk-test", client=FailingOpenAI()
    )
    assert brief is None
    assert notice is not None
    assert "invalid api key" in notice


def test_coaching_brief_returns_text_with_valid_client() -> None:
    class WorkingOpenAI:
        def __init__(self) -> None:
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._ok))

        def _ok(self, **kwargs: Any) -> Any:
            msg = SimpleNamespace(
                content="- Warm up for 5 minutes.\n- Add 1 rep weekly."
            )
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    plan = asyncio.run(build_weekly_plan(FakeCatalog(), split="push-pull-legs"))
    brief, notice = generate_coaching_brief(
        plan, api_key="sk-test", client=WorkingOpenAI()
    )
    assert notice is None
    assert brief is not None
    assert "Warm up" in brief


def test_payload_and_slug_helpers_and_parser() -> None:
    assert (
        slug_from_exercise(
            {"url": "https://movekit.com/exercises/barbell-bench-press?utm_source=mcp"}
        )
        == "barbell-bench-press"
    )
    assert extract_payload(SimpleNamespace(structuredContent={"a": 1}, content=[])) == {
        "a": 1
    }
    args = build_parser().parse_args(
        ["--split", "upper-lower", "--goal", "strength", "--no-llm"]
    )
    assert args.split == "upper-lower"
    assert args.goal == "strength"
    assert args.no_llm is True
