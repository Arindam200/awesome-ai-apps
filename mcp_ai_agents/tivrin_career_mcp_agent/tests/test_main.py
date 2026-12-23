import asyncio
import json
import sys
from types import SimpleNamespace

import pytest

from main import (
    build_direct_tool_call,
    build_parser,
    limit_text,
    list_all_tools,
    main,
    mcp_tool_to_openai,
    run_agent,
    run_direct,
    tool_result_text,
    validate_tool_arguments,
)

SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "maxLength": 200},
        "country": {"type": "string", "pattern": "^(?:[A-Za-z]{2}|REMOTE|remote|Remote|UK|uk|ABROAD|abroad)$"},
        "currency": {"type": "string", "minLength": 3, "maxLength": 3},
        "visa_sponsored": {"type": "boolean"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 25},
    },
    "required": ["query"],
    "additionalProperties": False,
}

SALARY_GUIDE_SCHEMA = {
    "type": "object",
    "properties": {
        "field": {"type": "string", "minLength": 2, "maxLength": 80},
        "experience": {"type": "string", "enum": ["fresher", "1-3", "3-7", "7+"]},
    },
    "required": ["field"],
    "additionalProperties": False,
}


def test_mcp_tool_to_openai_and_validation():
    tool = SimpleNamespace(name="search_jobs", description="Search jobs", inputSchema=SEARCH_SCHEMA)
    fn = mcp_tool_to_openai(tool)
    assert fn["function"]["name"] == "search_jobs"
    assert validate_tool_arguments("search_jobs", {"query": "python", "limit": 3}, SEARCH_SCHEMA) is None
    assert "required" in validate_tool_arguments("search_jobs", {"limit": 5}, SEARCH_SCHEMA)
    assert "does not accept" in validate_tool_arguments("search_jobs", {"query": "go", "bad": 1}, SEARCH_SCHEMA)
    assert "<= 25" in validate_tool_arguments("search_jobs", {"query": "python", "limit": 100}, SEARCH_SCHEMA)
    assert ">= 1" in validate_tool_arguments("search_jobs", {"query": "python", "limit": 0}, SEARCH_SCHEMA)
    assert "pattern" in validate_tool_arguments("search_jobs", {"query": "python", "country": "INDIA"}, SEARCH_SCHEMA)
    assert "length >= 3" in validate_tool_arguments("search_jobs", {"query": "python", "currency": "US"}, SEARCH_SCHEMA)
    assert validate_tool_arguments("get_market_salary_guide", {"field": "software", "experience": "1-3"}, SALARY_GUIDE_SCHEMA) is None
    assert "one of" in validate_tool_arguments("get_market_salary_guide", {"field": "software", "experience": "senior"}, SALARY_GUIDE_SCHEMA)

    combo_schema = {
        "type": "object",
        "properties": {
            "target": {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "string", "minLength": 2}]},
            "mode": {"oneOf": [{"const": "fast"}, {"const": "deep"}]},
            "strict_tag": {"allOf": [{"type": "string"}, {"minLength": 3}]},
            "forbidden": {"not": {"const": "bad"}},
            "blocked": False,
        },
        "additionalProperties": False,
    }
    assert validate_tool_arguments(
        "combo",
        {"target": "ok", "mode": "fast", "strict_tag": "yes", "forbidden": "good"},
        combo_schema,
    ) is None
    assert "anyOf" in validate_tool_arguments("combo", {"target": 0}, combo_schema)
    assert "oneOf" in validate_tool_arguments("combo", {"mode": "other"}, combo_schema)
    assert "length >= 3" in validate_tool_arguments("combo", {"strict_tag": "no"}, combo_schema)
    assert "must not match" in validate_tool_arguments("combo", {"forbidden": "bad"}, combo_schema)
    assert "disallowed by schema" in validate_tool_arguments("combo", {"blocked": 1}, combo_schema)


def test_limit_text_and_result_extraction():
    assert "truncated" in limit_text("x" * 20, max_chars=5)
    structured = SimpleNamespace(structuredContent={"total": 3, "jobs": []}, content=[])
    assert '"total": 3' in tool_result_text(structured)


def test_build_direct_tool_call():
    parser = build_parser()
    args = parser.parse_args(["--search", "mlops", "--country", "GB", "--visa-sponsored", "--limit", "4"])
    assert build_direct_tool_call(args) == (
        "search_jobs",
        {"query": "mlops", "country": "GB", "visa_sponsored": True, "limit": 4},
    )


class _StubSession:
    def __init__(self, tools, results):
        self._tools = tools
        self._results = results
        self.calls = []

    async def list_tools(self, cursor=None):
        return SimpleNamespace(tools=self._tools, nextCursor=None)

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return self._results[name]


def test_run_direct_and_agent_loop():
    tools = [SimpleNamespace(name="search_jobs", description="Search open jobs.", inputSchema=SEARCH_SCHEMA)]
    session = _StubSession(
        tools,
        {"search_jobs": SimpleNamespace(structuredContent={"total": 1, "jobs": [{"job_id": 10, "title": "AI Engineer"}]}, isError=False)},
    )

    listed = asyncio.run(run_direct("https://example.test/mcp", list_tools_flag=True, session=session))
    assert "[discover] 1 tool(s)" in listed

    direct_out = asyncio.run(
        run_direct("https://example.test/mcp", direct_call=("search_jobs", {"query": "AI Engineer"}), session=session)
    )
    assert "AI Engineer" in direct_out

    responses = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="",
                        tool_calls=[
                            SimpleNamespace(
                                id="call_1",
                                type="function",
                                function=SimpleNamespace(
                                    name="search_jobs",
                                    arguments=json.dumps({"query": "AI Engineer", "country": "DE"}),
                                ),
                            )
                        ],
                    )
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="Found 1 role: AI Engineer (job_id 10).", tool_calls=None)
                )
            ]
        ),
    ]

    class _StubCompletions:
        def __init__(self, items):
            self.items = items

        async def create(self, **kwargs):
            return self.items.pop(0)

    client = SimpleNamespace(chat=SimpleNamespace(completions=_StubCompletions(responses)))
    answer = asyncio.run(
        run_agent("Find AI Engineer jobs in Germany", api_key="test", session=session, client=client)
    )
    assert "AI Engineer" in answer
    assert len(session.calls) == 2


def test_list_all_tools_cycle_guard():
    class _CycleSession:
        async def list_tools(self, cursor=None):
            return SimpleNamespace(tools=[], nextCursor="loop")

    with pytest.raises(ValueError, match="repeated a cursor"):
        asyncio.run(list_all_tools(_CycleSession()))


def test_run_direct_raises_on_tool_or_schema_failure_while_agent_keeps_feedback(monkeypatch):
    tools = [SimpleNamespace(name="search_jobs", description="Search open jobs.", inputSchema=SEARCH_SCHEMA)]
    error_session = _StubSession(
        tools,
        {"search_jobs": SimpleNamespace(structuredContent=None, content=[SimpleNamespace(type="text", text="backend error")], isError=True)},
    )

    with pytest.raises(RuntimeError, match="MCP tool error: backend error"):
        asyncio.run(
            run_direct("https://example.test/mcp", direct_call=("search_jobs", {"query": "python", "limit": 3}), session=error_session)
        )

    with pytest.raises(RuntimeError, match="<= 25"):
        asyncio.run(
            run_direct("https://example.test/mcp", direct_call=("search_jobs", {"query": "python", "limit": 100}), session=error_session)
        )
    assert error_session.calls == [("search_jobs", {"query": "python", "limit": 3})]

    async def _fake_run_direct(**kwargs):
        raise RuntimeError("MCP tool error: failing status")

    monkeypatch.setattr("main.run_direct", _fake_run_direct)
    monkeypatch.setattr(sys, "argv", ["main.py", "--search", "python"])
    with pytest.raises(SystemExit, match="MCP tool error: failing status"):
        main()

    captured_tool_messages = []
    responses = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="",
                        tool_calls=[
                            SimpleNamespace(
                                id="call_err",
                                type="function",
                                function=SimpleNamespace(
                                    name="search_jobs",
                                    arguments=json.dumps({"query": "python", "limit": 100}),
                                ),
                            )
                        ],
                    )
                )
            ]
        ),
        SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="Handled invalid limit gracefully.", tool_calls=None))]
        ),
    ]

    class _ErrorCaptureCompletions:
        async def create(self, **kwargs):
            captured_tool_messages.append(kwargs["messages"][-1])
            return responses.pop(0)

    client = SimpleNamespace(chat=SimpleNamespace(completions=_ErrorCaptureCompletions()))
    answer = asyncio.run(run_agent("Search python jobs", api_key="test", session=error_session, client=client))
    assert "Handled invalid limit gracefully." in answer
    assert captured_tool_messages[-1]["role"] == "tool"
    assert "<= 25" in captured_tool_messages[-1]["content"]
