"""Core MCP catalog client, weekly split builder, and optional LLM coaching brief."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Literal

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from openai import OpenAI, OpenAIError

DEFAULT_MCP_URL = "https://movekit.com/mcp/catalog"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
REQUEST_TIMEOUT_SECONDS = 30.0

GOAL_PRESCRIPTIONS: dict[str, tuple[int, str, int]] = {
    "hypertrophy": (3, "8-12", 90),
    "strength": (4, "4-6", 150),
    "conditioning": (3, "12-18", 45),
}

WEEKLY_SPLITS: dict[str, list[tuple[str, list[str]]]] = {
    "upper-lower": [
        ("Day 1: Upper Strength", ["Chest", "Back", "Shoulders"]),
        ("Day 2: Lower Power", ["Quadriceps", "Hamstrings", "Core"]),
        ("Day 3: Upper Hypertrophy", ["Back", "Chest", "Biceps"]),
        ("Day 4: Lower Posterior", ["Glutes", "Hamstrings", "Calves"]),
    ],
    "push-pull-legs": [
        ("Day 1: Push", ["Chest", "Shoulders", "Triceps"]),
        ("Day 2: Pull", ["Back", "Biceps", "Core"]),
        ("Day 3: Legs", ["Quadriceps", "Hamstrings", "Glutes"]),
    ],
    "full-body": [
        ("Day 1: Full Body A", ["Quadriceps", "Chest", "Back"]),
        ("Day 2: Full Body B", ["Hamstrings", "Shoulders", "Core"]),
        ("Day 3: Full Body C", ["Glutes", "Chest", "Back"]),
    ],
}


@dataclass(frozen=True)
class ExerciseSlot:
    id: str
    slug: str
    name: str
    muscles: tuple[str, ...]
    equipment: tuple[str, ...]
    sets: int
    reps: str
    rest_seconds: int
    preview_url: str
    page_url: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "slug": self.slug,
            "name": self.name,
            "muscles": list(self.muscles),
            "equipment": list(self.equipment),
            "sets": self.sets,
            "reps": self.reps,
            "rest_seconds": self.rest_seconds,
            "preview_url": self.preview_url,
            "page_url": self.page_url,
        }


UnavailableReason = Literal["no_match", "exhausted"]


@dataclass(frozen=True)
class UnavailableSlot:
    muscle: str
    reason: UnavailableReason = "no_match"

    def to_dict(self) -> dict[str, str]:
        return {
            "muscle": self.muscle,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class DaySchedule:
    day: str
    exercises: tuple[ExerciseSlot, ...]
    unavailable_muscles: tuple[str, ...] = field(default_factory=tuple)
    unavailable_slots: tuple[UnavailableSlot, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "day": self.day,
            "exercises": [ex.to_dict() for ex in self.exercises],
            "unavailable_muscles": list(self.unavailable_muscles),
            "unavailable_slots": [slot.to_dict() for slot in self.unavailable_slots],
        }


@dataclass(frozen=True)
class AnchorSpotlight:
    slug: str
    name: str
    instructions: tuple[str, ...] = field(default_factory=tuple)
    common_mistakes: tuple[str, ...] = field(default_factory=tuple)
    alternatives: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "instructions": list(self.instructions),
            "common_mistakes": list(self.common_mistakes),
            "alternatives": list(self.alternatives),
        }


@dataclass(frozen=True)
class WeeklyPlanResult:
    split: str
    goal: str
    equipment: str | None
    discovered_tools: tuple[str, ...]
    muscle_groups_count: int
    equipment_types_count: int
    schedule: tuple[DaySchedule, ...]
    spotlight: AnchorSpotlight | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "split": self.split,
            "goal": self.goal,
            "equipment": self.equipment,
            "discovered_tools": list(self.discovered_tools),
            "muscle_groups_count": self.muscle_groups_count,
            "equipment_types_count": self.equipment_types_count,
            "schedule": [day.to_dict() for day in self.schedule],
            "spotlight": self.spotlight.to_dict() if self.spotlight else None,
        }


def extract_payload(result: Any) -> dict[str, Any]:
    """Read structured JSON from an MCP CallToolResult."""
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        return structured

    blocks = getattr(result, "content", None) or []
    joined = "\n".join(getattr(b, "text", "") or "" for b in blocks).strip()
    if not joined:
        return {}
    try:
        parsed = json.loads(joined)
        return parsed if isinstance(parsed, dict) else {"data": parsed}
    except json.JSONDecodeError:
        return {"text": joined}


def slug_from_exercise(item: dict[str, Any]) -> str:
    if item.get("slug"):
        return str(item["slug"])
    url = str(item.get("url") or "")
    if "/exercises/" in url:
        return url.split("/exercises/", 1)[1].split("?", 1)[0].strip("/")
    return str(item.get("id") or item.get("name", "")).lower().replace(" ", "-")


class MoveKitCatalogSession:
    """Typed wrapper over an active MCP ClientSession."""

    def __init__(self, session: ClientSession) -> None:
        self._session = session

    async def list_tool_names(self) -> list[str]:
        res = await self._session.list_tools()
        return [tool.name for tool in res.tools]

    async def call(
        self, tool_name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        clean = {k: v for k, v in (arguments or {}).items() if v is not None}
        res = await self._session.call_tool(
            tool_name,
            arguments=clean,
            read_timeout_seconds=timedelta(seconds=REQUEST_TIMEOUT_SECONDS),
        )
        payload = extract_payload(res)
        if getattr(res, "isError", False):
            raise RuntimeError(f"MCP tool '{tool_name}' failed: {payload}")
        return payload

    async def list_filters(self) -> dict[str, Any]:
        return await self.call("list_filters")

    async def search_exercises(
        self,
        *,
        muscle: str,
        equipment: str | None = None,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        payload = await self.call(
            "search_exercises",
            {
                "muscle": muscle,
                "equipment": equipment,
                "limit": max(1, min(limit, 20)),
            },
        )
        return list(payload.get("exercises") or [])

    async def get_exercise_cues(self, id_or_slug: str) -> dict[str, Any]:
        payload = await self.call("get_exercise_cues", {"idOrSlug": id_or_slug})
        return dict(payload.get("exercise") or payload)

    async def find_alternatives(
        self,
        id_or_slug: str,
        *,
        exclude_slugs: list[str] | None = None,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        payload = await self.call(
            "find_alternatives",
            {
                "idOrSlug": id_or_slug,
                "excludeSlugs": exclude_slugs,
                "limit": max(1, min(limit, 10)),
            },
        )
        return list(payload.get("alternatives") or [])


@asynccontextmanager
async def connect_catalog(
    server_url: str = DEFAULT_MCP_URL,
) -> AsyncIterator[MoveKitCatalogSession]:
    """Open a Streamable HTTP MCP connection to the MoveKit catalog."""
    http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(REQUEST_TIMEOUT_SECONDS),
        follow_redirects=True,
    )
    async with (
        http_client,
        streamable_http_client(server_url, http_client=http_client) as (
            read_stream,
            write_stream,
            _,
        ),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        yield MoveKitCatalogSession(session)


async def build_weekly_plan(
    catalog: MoveKitCatalogSession,
    *,
    split: str = "push-pull-legs",
    goal: str = "hypertrophy",
    equipment: str | None = None,
) -> WeeklyPlanResult:
    """Assemble a weekly workout split, anchor cues, and swaps over live MCP."""
    if split not in WEEKLY_SPLITS:
        raise ValueError(f"Unsupported split '{split}'.")
    if goal not in GOAL_PRESCRIPTIONS:
        raise ValueError(f"Unsupported goal '{goal}'.")

    tool_names = await catalog.list_tool_names()
    filters = await catalog.list_filters()
    muscle_count = len(filters.get("muscles") or [])
    equipment_count = len(filters.get("equipment") or [])

    sets, reps, rest_seconds = GOAL_PRESCRIPTIONS[goal]
    search_cache: dict[str, list[dict[str, Any]]] = {}
    used_slugs: set[str] = set()
    schedule: list[DaySchedule] = []
    anchor: ExerciseSlot | None = None

    for day_name, target_muscles in WEEKLY_SPLITS[split]:
        day_slots: list[ExerciseSlot] = []
        unavailable: list[str] = []
        unavailable_slots: list[UnavailableSlot] = []
        for slot_idx, muscle in enumerate(target_muscles):
            if muscle not in search_cache:
                found = await catalog.search_exercises(
                    muscle=muscle,
                    equipment=equipment,
                    limit=12,
                )
                search_cache[muscle] = found

            candidates = search_cache[muscle]
            primary_first = [
                c for c in candidates if muscle in (c.get("muscles") or [])
            ]
            ordered = primary_first + [c for c in candidates if c not in primary_first]

            picked = None
            for cand in ordered:
                slug = slug_from_exercise(cand)
                if slug not in used_slugs:
                    picked = cand
                    used_slugs.add(slug)
                    break

            if not picked:
                reason: UnavailableReason = "exhausted" if candidates else "no_match"
                unavailable.append(muscle)
                unavailable_slots.append(UnavailableSlot(muscle=muscle, reason=reason))
                continue

            slug = slug_from_exercise(picked)
            slot = ExerciseSlot(
                id=str(picked.get("id") or ""),
                slug=slug,
                name=str(picked.get("name") or slug),
                muscles=tuple(picked.get("muscles") or [muscle]),
                equipment=tuple(picked.get("equipment") or ()),
                sets=sets + (1 if slot_idx == 0 else 0),
                reps=reps,
                rest_seconds=rest_seconds,
                preview_url=str(picked.get("preview") or ""),
                page_url=str(picked.get("url") or ""),
            )
            day_slots.append(slot)
            if anchor is None:
                anchor = slot

        schedule.append(
            DaySchedule(
                day=day_name,
                exercises=tuple(day_slots),
                unavailable_muscles=tuple(unavailable),
                unavailable_slots=tuple(unavailable_slots),
            )
        )

    spotlight: AnchorSpotlight | None = None
    if anchor is not None:
        cues_data = await catalog.get_exercise_cues(anchor.slug)
        alts = await catalog.find_alternatives(
            anchor.slug,
            exclude_slugs=sorted(used_slugs),
            limit=3,
        )
        spotlight = AnchorSpotlight(
            slug=anchor.slug,
            name=anchor.name,
            instructions=tuple(
                str(x) for x in (cues_data.get("instructions") or [])[:3]
            ),
            common_mistakes=tuple(
                str(x) for x in (cues_data.get("commonMistakes") or [])[:2]
            ),
            alternatives=tuple(
                {
                    "name": str(a.get("name") or a.get("slug") or ""),
                    "equipment": list(a.get("equipment") or []),
                    "preview": str(a.get("preview") or ""),
                }
                for a in alts[:3]
            ),
        )

    return WeeklyPlanResult(
        split=split,
        goal=goal,
        equipment=equipment,
        discovered_tools=tuple(tool_names),
        muscle_groups_count=muscle_count,
        equipment_types_count=equipment_count,
        schedule=tuple(schedule),
        spotlight=spotlight,
    )


def generate_coaching_brief(
    plan: WeeklyPlanResult,
    *,
    api_key: str | None,
    model: str = DEFAULT_OPENAI_MODEL,
    base_url: str | None = None,
    client: Any | None = None,
) -> tuple[str | None, str | None]:
    """Generate an optional concise coaching brief; never raises on missing/bad LLM creds."""
    key = (api_key or "").strip()
    if client is None and (not key or key == "your_openai_api_key_here"):
        return (
            None,
            "OPENAI_API_KEY is not set; skipped optional LLM coaching brief.",
        )

    summary_lines = [
        f"Split: {plan.split} | Goal: {plan.goal} | Equipment: {plan.equipment or 'Any'}"
    ]
    for day in plan.schedule:
        names = ", ".join(f"{ex.name} ({ex.sets}x{ex.reps})" for ex in day.exercises)
        summary_lines.append(f"- {day.day}: {names}")

    try:
        llm = client or OpenAI(api_key=key, base_url=base_url or None, timeout=30.0)
        response = llm.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a concise strength coach. Write a 4-bullet progression "
                        "and warm-up brief for the exact exercises listed. Do not invent "
                        "new exercises. Remind the reader this is not medical advice."
                    ),
                },
                {"role": "user", "content": "\n".join(summary_lines)},
            ],
            max_tokens=280,
        )
        content = (response.choices[0].message.content or "").strip()
        if not content:
            return None, "Model returned an empty response; skipped coaching brief."
        return content, None
    except (OpenAIError, httpx.HTTPError, RuntimeError, ValueError, OSError) as exc:
        return None, f"LLM coaching brief skipped ({exc.__class__.__name__}: {exc})."
