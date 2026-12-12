"""Career and global job market intelligence agent over Tivrin's hosted Streamable HTTP MCP server."""

from __future__ import annotations

import argparse
import asyncio
import builtins
import json
import os
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from anyio import BrokenResourceError, ClosedResourceError, EndOfStream
from dotenv import load_dotenv
from httpx import HTTPError
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from openai import AsyncOpenAI, OpenAIError

load_dotenv()

DEFAULT_MCP_SERVER_URL = "https://tivrin.com/mcp/public"
DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_MAX_TOOL_CALLS = 6
READ_TIMEOUT_SECONDS = 120
MAX_TOOL_RESULT_CHARS = 12_000
MAX_TRACE_CHARS = 500
MAX_TOOL_DISCOVERY_PAGES = 100
OPENAI_FUNCTION_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_EXCEPTION_GROUP_TYPES: tuple[type[BaseException], ...] = (
    (builtins.ExceptionGroup,) if hasattr(builtins, "ExceptionGroup") else ()
)
_MCP_RUNTIME_ERRORS: tuple[type[BaseException], ...] = (
    BrokenResourceError,
    ClosedResourceError,
    EndOfStream,
    HTTPError,
    LookupError,
    McpError,
    OSError,
    RuntimeError,
    TimeoutError,
    TypeError,
    ValueError,
    *_EXCEPTION_GROUP_TYPES,
)
_AGENT_RUNTIME_ERRORS: tuple[type[BaseException], ...] = (*_MCP_RUNTIME_ERRORS, OpenAIError)

SYSTEM_PROMPT = (
    "You are a career and global hiring market assistant connected to Tivrin's zero-auth MCP "
    "server covering 28 global markets. Use the discovered MCP tools to inspect real open roles, visa "
    "sponsorship filters, employer-stated salary benchmarks, field counts, and talent supply. "
    "Ground every figure, company, salary range, and URL directly in returned tool data."
)

JSON_TYPE_CHECKS: dict[str, Any] = {
    "string": lambda value: isinstance(value, str),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "integer": lambda value: (
        (isinstance(value, int) and not isinstance(value, bool))
        or (isinstance(value, float) and value.is_integer())
    ),
    "boolean": lambda value: isinstance(value, bool),
}


def limit_text(text: str, max_chars: int = MAX_TOOL_RESULT_CHARS) -> str:
    """Truncate text cleanly before injecting it into model context or traces."""
    if len(text) <= max_chars:
        return text
    omitted = len(text) - max_chars
    return f"{text[:max_chars]}\n[truncated {omitted} characters]"


def explain_error(exc: BaseException) -> str:
    """Flatten nested ExceptionGroup failures into a concise single-line message."""
    group_type = getattr(builtins, "BaseExceptionGroup", None)
    if group_type and isinstance(exc, group_type):
        parts = [explain_error(child) for child in exc.exceptions]
        return "; ".join(part for part in parts if part)
    return str(exc) or exc.__class__.__name__


def _json_type_matches(value: Any, expected: str) -> bool | None:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "null":
        return value is None
    check = JSON_TYPE_CHECKS.get(expected)
    return check(value) if check else None


def _json_value_equals(left: Any, right: Any) -> bool:
    """Compare JSON values without treating bools as ints."""
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left is right
    return left == right


def _validate_value(tool_name: str, field_path: str, value: Any, schema: Any) -> str | None:
    """Validate one value against JSON Schema rules and combinators."""
    label = field_path or "<root>"
    if schema is True:
        return None
    if schema is False:
        return f"argument {label!r} of tool {tool_name!r} is disallowed by schema"
    if not isinstance(schema, dict):
        return None

    all_of = schema.get("allOf")
    if isinstance(all_of, list):
        for subschema in all_of:
            sub_error = _validate_value(tool_name, field_path, value, subschema)
            if sub_error:
                return sub_error

    any_of = schema.get("anyOf")
    if isinstance(any_of, list) and any_of:
        sub_errors = [_validate_value(tool_name, field_path, value, subschema) for subschema in any_of]
        if all(err is not None for err in sub_errors):
            return f"argument {label!r} of tool {tool_name!r} failed anyOf schema constraint: {sub_errors[0]}"

    one_of = schema.get("oneOf")
    if isinstance(one_of, list) and one_of:
        matches = sum(1 for subschema in one_of if _validate_value(tool_name, field_path, value, subschema) is None)
        if matches != 1:
            return f"argument {label!r} of tool {tool_name!r} must match exactly one oneOf schema (matched {matches})"

    if "not" in schema and _validate_value(tool_name, field_path, value, schema["not"]) is None:
        return f"argument {label!r} of tool {tool_name!r} must not match disallowed schema"

    declared = schema.get("type")
    if isinstance(declared, str):
        types = [declared]
    elif isinstance(declared, list):
        types = [entry for entry in declared if isinstance(entry, str)]
    else:
        types = []

    if types:
        if "null" in types and value is None:
            return None
        checks = [entry for entry in types if entry != "null"] or types
        results = [_json_type_matches(value, entry) for entry in checks]
        if not any(matched is True for matched in results) and not all(
            matched is None for matched in results
        ):
            return f"argument {field_path!r} of tool {tool_name!r} must match type {' or '.join(checks)}"

    if "const" in schema and not _json_value_equals(value, schema["const"]):
        return f"argument {field_path!r} of tool {tool_name!r} must equal {schema['const']!r}"

    enum_values = schema.get("enum")
    if isinstance(enum_values, list) and not any(
        _json_value_equals(value, allowed) for allowed in enum_values
    ):
        allowed_text = ", ".join(repr(item) for item in enum_values)
        return f"argument {field_path!r} of tool {tool_name!r} must be one of: {allowed_text}"

    if isinstance(value, str):
        min_len = schema.get("minLength")
        if isinstance(min_len, int) and not isinstance(min_len, bool) and len(value) < min_len:
            return f"argument {field_path!r} of tool {tool_name!r} must have length >= {min_len}"
        max_len = schema.get("maxLength")
        if isinstance(max_len, int) and not isinstance(max_len, bool) and len(value) > max_len:
            return f"argument {field_path!r} of tool {tool_name!r} must have length <= {max_len}"
        pattern = schema.get("pattern")
        if isinstance(pattern, str):
            try:
                if not re.search(pattern, value):
                    return f"argument {field_path!r} of tool {tool_name!r} must match pattern {pattern!r}"
            except re.error:
                pass

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = schema.get("minimum")
        excl_min = schema.get("exclusiveMinimum")
        if isinstance(minimum, (int, float)) and not isinstance(minimum, bool):
            if excl_min is True and value <= minimum:
                return f"argument {field_path!r} of tool {tool_name!r} must be > {minimum}"
            if excl_min is not True and value < minimum:
                return f"argument {field_path!r} of tool {tool_name!r} must be >= {minimum}"
        if isinstance(excl_min, (int, float)) and not isinstance(excl_min, bool) and value <= excl_min:
            return f"argument {field_path!r} of tool {tool_name!r} must be > {excl_min}"

        maximum = schema.get("maximum")
        excl_max = schema.get("exclusiveMaximum")
        if isinstance(maximum, (int, float)) and not isinstance(maximum, bool):
            if excl_max is True and value >= maximum:
                return f"argument {field_path!r} of tool {tool_name!r} must be < {maximum}"
            if excl_max is not True and value > maximum:
                return f"argument {field_path!r} of tool {tool_name!r} must be <= {maximum}"
        if isinstance(excl_max, (int, float)) and not isinstance(excl_max, bool) and value >= excl_max:
            return f"argument {field_path!r} of tool {tool_name!r} must be < {excl_max}"

        multiple_of = schema.get("multipleOf")
        if isinstance(multiple_of, (int, float)) and not isinstance(multiple_of, bool) and multiple_of > 0:
            try:
                if Decimal(str(value)) % Decimal(str(multiple_of)) != 0:
                    return f"argument {field_path!r} of tool {tool_name!r} must be a multiple of {multiple_of}"
            except (InvalidOperation, ZeroDivisionError):
                pass

    if isinstance(value, list):
        min_items = schema.get("minItems")
        if isinstance(min_items, int) and not isinstance(min_items, bool) and len(value) < min_items:
            return f"argument {field_path!r} of tool {tool_name!r} must have at least {min_items} item(s)"
        max_items = schema.get("maxItems")
        if isinstance(max_items, int) and not isinstance(max_items, bool) and len(value) > max_items:
            return f"argument {field_path!r} of tool {tool_name!r} must have at most {max_items} item(s)"
        if schema.get("uniqueItems") is True:
            seen_items: list[Any] = []
            for item in value:
                if any(_json_value_equals(item, existing) for existing in seen_items):
                    return f"argument {field_path!r} of tool {tool_name!r} items must be unique"
                seen_items.append(item)
        item_schema = schema.get("items")
        if isinstance(item_schema, (dict, bool)):
            for idx, item in enumerate(value):
                item_error = _validate_value(tool_name, f"{field_path}[{idx}]", item, item_schema)
                if item_error:
                    return item_error

    if isinstance(value, dict):
        raw_properties = schema.get("properties")
        properties = raw_properties if isinstance(raw_properties, dict) else {}
        raw_required = schema.get("required")
        required = (
            [key for key in raw_required if isinstance(key, str)]
            if isinstance(raw_required, (list, tuple))
            else []
        )
        missing = [key for key in required if key not in value]
        if missing:
            prefix = f"{field_path}." if field_path else ""
            missing_paths = ", ".join(f"{prefix}{key}" for key in missing)
            return f"tool {tool_name!r} missing required argument(s): {missing_paths}"

        additional = schema.get("additionalProperties")
        if additional is False:
            unknown = [key for key in value if key not in properties]
            if unknown:
                return f"tool {tool_name!r} does not accept argument(s): {', '.join(unknown)}"

        for key, prop_value in value.items():
            child_path = f"{field_path}.{key}" if field_path else key
            if key in properties and isinstance(properties[key], (dict, bool)):
                prop_error = _validate_value(tool_name, child_path, prop_value, properties[key])
                if prop_error:
                    return prop_error
            elif isinstance(additional, (dict, bool)):
                extra_error = _validate_value(tool_name, child_path, prop_value, additional)
                if extra_error:
                    return extra_error

    return None


def validate_tool_arguments(
    name: str, arguments: dict[str, Any], schema: dict[str, Any] | bool
) -> str | None:
    """Validate tool arguments against supported JSON Schema keywords and combinators."""
    if not isinstance(schema, (dict, bool)):
        return None
    if not isinstance(arguments, dict):
        return f"tool {name!r} arguments must be a JSON object"
    return _validate_value(name, "", arguments, schema)


def mcp_tool_to_openai(tool: Any) -> dict[str, Any]:
    """Convert one MCP Tool object to an OpenAI chat function tool definition."""
    name = getattr(tool, "name", "")
    if not OPENAI_FUNCTION_NAME.fullmatch(name):
        raise ValueError(f"MCP tool name {name!r} is invalid for OpenAI functions.")

    input_schema = getattr(tool, "inputSchema", None)
    if input_schema is None:
        input_schema = {}
    if not isinstance(input_schema, dict) or input_schema.get("type", "object") != "object":
        raise ValueError(f"MCP tool {name!r} inputSchema must be a JSON object schema.")

    parameters = dict(input_schema)
    parameters.setdefault("type", "object")
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": getattr(tool, "description", "") or "",
            "parameters": parameters,
        },
    }


def tool_result_text(result: Any) -> str:
    """Extract compact JSON or text blocks from an MCP tool result."""
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return limit_text(json.dumps(structured, indent=2, ensure_ascii=False, default=str))

    chunks: list[str] = []
    for block in getattr(result, "content", None) or []:
        block_type = getattr(block, "type", block.__class__.__name__)
        text = getattr(block, "text", None)
        if block_type == "text" and isinstance(text, str):
            chunks.append(text)
        else:
            chunks.append(f"[{block_type} content omitted]")
    return limit_text("\n\n".join(chunks) or "(empty result)")


async def list_all_tools(session: ClientSession) -> list[Any]:
    """Paginate through all tools registered on the connected MCP server."""
    tools: list[Any] = []
    cursor = None
    seen_cursors: set[str] = set()
    for _ in range(MAX_TOOL_DISCOVERY_PAGES):
        page = await session.list_tools(cursor=cursor)
        tools.extend(page.tools)
        cursor = getattr(page, "nextCursor", None)
        if not cursor:
            return tools
        if cursor in seen_cursors:
            raise ValueError("MCP tool pagination repeated a cursor.")
        seen_cursors.add(cursor)
    raise ValueError(f"MCP tool pagination exceeded {MAX_TOOL_DISCOVERY_PAGES} pages.")


def build_direct_tool_call(args: argparse.Namespace) -> tuple[str, dict[str, Any]] | None:
    """Convert direct CLI flags into a single zero-LLM MCP tool call."""
    def clean(payload: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in payload.items() if v is not None and v != ""}

    if getattr(args, "search", None) is not None:
        return (
            "search_jobs",
            clean(
                {
                    "query": args.search,
                    "country": getattr(args, "country", None),
                    "city": getattr(args, "city", None),
                    "remote": True if getattr(args, "remote", False) else None,
                    "visa_sponsored": True if getattr(args, "visa_sponsored", False) else None,
                    "experience_years": getattr(args, "experience_years", None),
                    "currency": getattr(args, "currency", None),
                    "limit": getattr(args, "limit", None),
                }
            ),
        )
    if getattr(args, "job_id", None) is not None:
        return ("get_job", {"job_id": args.job_id})
    if getattr(args, "salary", None) is not None:
        return (
            "salary_for_role",
            clean(
                {
                    "role": args.salary,
                    "country": getattr(args, "country", None),
                    "city": getattr(args, "city", None),
                    "experience_years": getattr(args, "experience_years", None),
                    "visa_sponsored": True if getattr(args, "visa_sponsored", False) else None,
                    "currency": getattr(args, "currency", None),
                }
            ),
        )
    if getattr(args, "fields", None) is not None:
        return ("list_fields", clean({"query": args.fields}))
    if getattr(args, "salary_guide", None) is not None:
        return (
            "get_market_salary_guide",
            clean(
                {
                    "field": args.salary_guide,
                    "experience": getattr(args, "experience", None),
                    "city": getattr(args, "city", None),
                }
            ),
        )
    return None


async def _invoke_tool(
    session: ClientSession,
    name: str,
    arguments: dict[str, Any],
    schemas: dict[str, dict[str, Any]],
) -> tuple[str, bool]:
    """Validate and invoke an MCP tool, returning (output_text, ok)."""
    if name not in schemas:
        return (f"Error: unknown MCP tool {name!r}.", False)
    schema_error = validate_tool_arguments(name, arguments, schemas[name])
    if schema_error:
        return (f"Error: {schema_error}", False)
    try:
        result = await session.call_tool(name, arguments)
    except _MCP_RUNTIME_ERRORS as exc:
        return (f"Error calling MCP tool {name!r}: {explain_error(exc)}", False)

    output = tool_result_text(result)
    if getattr(result, "isError", False) or getattr(result, "is_error", False):
        return (f"MCP tool error: {output}", False)
    return (output, True)


async def run_direct(
    server_url: str,
    list_tools_flag: bool = False,
    direct_call: tuple[str, dict[str, Any]] | None = None,
    session: Any = None,
) -> str:
    """Execute tool discovery or a direct query with zero LLM keys required."""

    async def _execute(active_session: ClientSession) -> str:
        discovered = await list_all_tools(active_session)
        if list_tools_flag and direct_call is None:
            lines = [f"[discover] {len(discovered)} tool(s)"]
            for tool in discovered:
                summary = (getattr(tool, "description", None) or "No description").splitlines()[0]
                lines.append(f"- {tool.name}: {summary}")
            text = "\n".join(lines)
            print(text)
            return text

        assert direct_call is not None
        tool_name, arguments = direct_call
        schemas = {tool.name: (getattr(tool, "inputSchema", None) or {}) for tool in discovered}
        print(f"[mcp -> direct] {tool_name} {limit_text(json.dumps(arguments), MAX_TRACE_CHARS)}")
        text, ok = await _invoke_tool(active_session, tool_name, arguments, schemas)
        print(text)
        if not ok:
            raise RuntimeError(text)
        return text

    if session is not None:
        return await _execute(session)

    print(f"[connect] {server_url}")
    async with (
        streamable_http_client(server_url) as (read_stream, write_stream, _),
        ClientSession(
            read_stream,
            write_stream,
            read_timeout_seconds=timedelta(seconds=READ_TIMEOUT_SECONDS),
        ) as live_session,
    ):
        await live_session.initialize()
        return await _execute(live_session)


async def _agent_session_loop(
    session: ClientSession,
    client: Any,
    task: str,
    model: str,
    max_tool_calls: int,
) -> str:
    discovered = await list_all_tools(session)
    openai_tools = [mcp_tool_to_openai(tool) for tool in discovered]
    schemas = {tool.name: (getattr(tool, "inputSchema", None) or {}) for tool in discovered}
    print(f"[discover] {len(discovered)} tool(s)")

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task},
    ]
    call_count = 0

    while True:
        request: dict[str, Any] = {"model": model, "messages": messages}
        if call_count < max_tool_calls:
            request.update(tools=openai_tools, tool_choice="auto", parallel_tool_calls=False)

        response = await client.chat.completions.create(**request)
        msg = response.choices[0].message
        seen_ids: set[str] = set()
        tool_calls = []
        for call in getattr(msg, "tool_calls", None) or []:
            cid = getattr(call, "id", None)
            if isinstance(cid, str) and cid and cid not in seen_ids:
                seen_ids.add(cid)
                tool_calls.append(call)

        if tool_calls and call_count >= max_tool_calls:
            raise RuntimeError("Tool call budget exceeded.")

        replay: dict[str, Any] = {"role": "assistant", "content": getattr(msg, "content", None) or ""}
        if tool_calls:
            replay["tool_calls"] = [
                {
                    "id": c.id,
                    "type": getattr(c, "type", None) or "function",
                    "function": {
                        "name": getattr(c.function, "name", None) or "",
                        "arguments": getattr(c.function, "arguments", None) or "{}",
                    },
                }
                for c in tool_calls
            ]
        messages.append(replay)

        if not tool_calls:
            answer = getattr(msg, "content", None) or "No final answer returned."
            print(f"[final]\n{answer}")
            return answer

        for call in tool_calls:
            call_count += 1
            t_name = call.function.name
            raw_args = (call.function.arguments or "").strip()
            print(f"[openai -> mcp] {t_name} {limit_text(raw_args, MAX_TRACE_CHARS)}")
            if call_count > max_tool_calls:
                result_text = "Skipped: tool call budget exhausted."
            else:
                try:
                    parsed = json.loads(raw_args) if raw_args else {}
                    if not isinstance(parsed, dict):
                        raise TypeError("tool arguments must be a JSON object")
                except (json.JSONDecodeError, TypeError) as exc:
                    result_text = f"Error: invalid tool arguments: {exc}"
                else:
                    result_text, _ = await _invoke_tool(session, t_name, parsed, schemas)

            print(f"[mcp -> openai] {limit_text(result_text, MAX_TRACE_CHARS)}")
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result_text})


async def run_agent(
    task: str,
    api_key: str,
    model: str = DEFAULT_MODEL,
    server_url: str = DEFAULT_MCP_SERVER_URL,
    max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    session: Any = None,
    client: Any = None,
) -> str:
    """Connect to Tivrin MCP and answer a natural-language career/hiring prompt."""
    if session is not None and client is not None:
        return await _agent_session_loop(session, client, task, model, max_tool_calls)

    print(f"[connect] {server_url}")
    async with (
        streamable_http_client(server_url) as (read_stream, write_stream, _),
        ClientSession(
            read_stream,
            write_stream,
            read_timeout_seconds=timedelta(seconds=READ_TIMEOUT_SECONDS),
        ) as live_session,
        AsyncOpenAI(api_key=api_key, timeout=READ_TIMEOUT_SECONDS) as live_client,
    ):
        await live_session.initialize()
        return await _agent_session_loop(
            live_session, live_client, task, model, max_tool_calls
        )


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for direct MCP and OpenAI agent modes."""
    parser = argparse.ArgumentParser(
        description="Tivrin Career & Global Job Market Intelligence Agent (MCP)."
    )
    parser.add_argument("task", nargs="?", help="Natural-language prompt (requires OPENAI_API_KEY)")
    parser.add_argument("--list-tools", action="store_true", help="List live MCP tools without OpenAI")
    parser.add_argument("--search", help="Direct zero-key job search query")
    parser.add_argument("--job-id", type=int, help="Direct zero-key job details by job_id")
    parser.add_argument("--salary", help="Direct zero-key role salary benchmark")
    parser.add_argument("--fields", nargs="?", const="", help="List job fields with open counts")
    parser.add_argument("--salary-guide", help="Weekly India market salary guide for a field id")
    parser.add_argument("--country", help="ISO country code (IN, US, GB, DE, AE, SG, etc.) or REMOTE")
    parser.add_argument("--city", help="City filter")
    parser.add_argument("--remote", action="store_true", help="Only remote roles")
    parser.add_argument("--visa-sponsored", action="store_true", help="Only visa-sponsored roles")
    parser.add_argument("--experience-years", type=float, help="Years of experience (0 for freshers)")
    parser.add_argument("--experience", help="Experience band for --salary-guide")
    parser.add_argument("--currency", help="Approximate display currency (INR, USD, EUR, GBP, SGD)")
    parser.add_argument("--limit", type=int, default=10, help="Results per page (1..25)")
    parser.add_argument("--server-url", default=os.getenv("MCP_SERVER_URL", DEFAULT_MCP_SERVER_URL))
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", DEFAULT_MODEL))
    parser.add_argument("--max-tool-calls", type=int, default=DEFAULT_MAX_TOOL_CALLS)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.max_tool_calls < 1:
        parser.error("--max-tool-calls must be at least 1")

    direct_call = build_direct_tool_call(args)
    if args.list_tools or direct_call is not None:
        try:
            asyncio.run(
                run_direct(
                    server_url=args.server_url,
                    list_tools_flag=args.list_tools,
                    direct_call=direct_call,
                )
            )
        except _MCP_RUNTIME_ERRORS as exc:
            raise SystemExit(f"MCP error: {explain_error(exc)}") from None
        return

    if not args.task:
        parser.error("Provide a prompt or a direct flag such as --list-tools or --search")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit(
            "OPENAI_API_KEY is missing. Pass --list-tools, --search, or --salary for zero-key usage."
        )

    try:
        asyncio.run(
            run_agent(
                task=args.task,
                api_key=api_key,
                model=args.model,
                server_url=args.server_url,
                max_tool_calls=args.max_tool_calls,
            )
        )
    except _AGENT_RUNTIME_ERRORS as exc:
        raise SystemExit(f"Agent failed: {explain_error(exc)}") from None


if __name__ == "__main__":
    main()
