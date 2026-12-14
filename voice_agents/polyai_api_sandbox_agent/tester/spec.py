"""Load an OpenAPI 3 spec and turn it into short, voice-sized summaries.

The full spec never goes into the model's prompt (Dialog-RSN-1 has a 32k context window).
The agent asks for what it needs through `list_endpoints` and `describe_endpoint`.
"""

from __future__ import annotations

import copy
import difflib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx
import yaml

HTTP_METHODS = ("get", "post", "put", "patch", "delete")


@dataclass
class Endpoint:
    method: str
    path: str
    summary: str
    requires_auth: bool
    required_fields: list[str] = field(default_factory=list)
    path_params: list[str] = field(default_factory=list)
    query_params: list[str] = field(default_factory=list)
    example_body: dict | None = None
    example_path_params: dict = field(default_factory=dict)
    responses: dict[str, str] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.method} {self.path}"


class Spec:
    def __init__(self, raw: dict):
        self.raw = raw
        self.title = raw.get("info", {}).get("title", "API")
        # Set by the bundled sandbox, where write requests (PATCH, DELETE) are safe to send.
        self.is_sandbox = bool(raw.get("info", {}).get("x-sandbox"))
        self.endpoints: dict[str, Endpoint] = {}
        for path, item in raw.get("paths", {}).items():
            if isinstance(item, dict) and "$ref" in item:
                shared = self._lookup(item["$ref"])
                local = {k: v for k, v in item.items() if k != "$ref"}
                item = {**shared, **local} if isinstance(shared, dict) else local
            if not isinstance(item, dict):
                continue
            for method in HTTP_METHODS:
                if method in item:
                    ep = self._build(method.upper(), path, item[method], item)
                    self.endpoints[ep.key] = ep

    # ---------------------------------------------------------------- loading
    @classmethod
    def load(cls, source: str) -> Spec:
        if source.startswith(("http://", "https://")):
            resp = httpx.get(source, timeout=15)
            resp.raise_for_status()
            text = resp.text
        else:
            text = Path(source).read_text(encoding="utf-8")
        raw = json.loads(text) if text.lstrip().startswith("{") else yaml.safe_load(text)
        if not isinstance(raw, dict):  # ValueError: the page's spec-error handler shows it
            msg = f"The OpenAPI spec at {source} is empty or is not a JSON/YAML object"
            raise ValueError(msg)  # noqa: TRY004
        return cls(raw)

    # ---------------------------------------------------------------- lookup
    def find(self, method: str, path: str) -> Endpoint | None:
        found = self.match(method, path)
        return found[0] if found else None

    def match(self, method: str, path: str) -> tuple[Endpoint, dict[str, str]] | None:
        """Find the endpoint for a method and path, and pull out the path parameters.

        Accepts the template ("/api/orders/{order_id}"), a concrete path ("/api/orders/1001"),
        or a path missing its prefix ("/checkout"). Literal segments beat parameters, so
        "/api/products/search" is the search endpoint, not a product called "search".
        """
        method, segments = method.upper().strip(), _segments(path)
        scored = []
        for ep in self.endpoints.values():
            if ep.method != method:
                continue
            hit = _match_segments(_segments(ep.path), segments)
            if hit:
                params, full, literals = hit
                scored.append(((full, literals), ep, params))
        if not scored:
            return None
        scored.sort(key=lambda item: item[0], reverse=True)
        if len(scored) > 1 and scored[0][0] == scored[1][0]:
            return None  # ambiguous: two endpoints fit equally well
        return scored[0][1], scored[0][2]

    def explain_miss(self, method: str, path: str) -> str:
        """A helpful sentence for when `match` finds nothing."""
        method, segments = method.upper().strip(), _segments(path)
        same_method = sorted(
            ep.path
            for ep in self.endpoints.values()
            if ep.method == method and _match_segments(_segments(ep.path), segments)
        )
        if len(same_method) > 1:  # `match` refused to guess between these
            return (
                f"{method} {path} matches more than one endpoint: {', '.join(same_method)}. "
                "Use the full path."
            )
        other_methods = sorted(
            {
                ep.method
                for ep in self.endpoints.values()
                if _match_segments(_segments(ep.path), segments)
            }
        )
        if other_methods:
            return f"{path} has no {method} endpoint. It supports {', '.join(other_methods)}."
        paths = sorted({ep.path for ep in self.endpoints.values()})
        close = difflib.get_close_matches("/" + "/".join(segments), paths, n=3, cutoff=0.4)
        hint = f" Closest: {', '.join(close)}." if close else ""
        return f"No endpoint matches {method} {path}.{hint}"

    # ---------------------------------------------------------------- parsing
    def _lookup(self, ref: Any) -> Any:
        """What a local $ref ("#/components/...") points to, or None if it can't be found.

        References to other files aren't followed.
        """
        if not isinstance(ref, str) or not ref.startswith("#/"):
            return None
        target: Any = self.raw
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if isinstance(target, dict) and part in target:
                target = target[part]
            elif isinstance(target, list) and part.isdigit() and int(part) < len(target):
                target = target[int(part)]
            else:
                return None
        return target

    def _resolve(self, node: Any, expanding: tuple[str, ...] = ()) -> Any:
        """Inline every $ref (local refs only), so the rest of the code sees plain schemas.

        `expanding` holds the refs being expanded on the current branch. A schema that
        contains itself (a tree whose children are the same type) stops there instead of
        expanding forever. A ref that can't be found becomes an empty schema.
        """
        if isinstance(node, dict):
            if "$ref" in node:
                ref = node["$ref"]
                if ref in expanding:
                    name = str(ref).rsplit("/", 1)[-1]
                    return {"type": "object", "description": f"(recursive: {name})"}
                target = self._lookup(ref)
                if target is None:
                    return {}
                return self._resolve(copy.deepcopy(target), (*expanding, ref))
            return {k: self._resolve(v, expanding) for k, v in node.items()}
        if isinstance(node, list):
            return [self._resolve(v, expanding) for v in node]
        return node

    def _build(self, method: str, path: str, op: dict, path_item: dict) -> Endpoint:
        op = self._resolve(op)
        params = self._resolve(path_item.get("parameters", [])) + op.get("parameters", [])
        header_names = {p["name"].lower() for p in params if p.get("in") == "header"}
        security = op.get("security", self.raw.get("security"))
        # An empty alternative ({}) in the list means anonymous access is also allowed.
        anonymous_ok = isinstance(security, list) and any(
            isinstance(option, dict) and not option for option in security
        )
        requires_auth = (bool(security) and not anonymous_ok) or "authorization" in header_names

        body_schema = (
            op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
        )
        required = _required_paths(body_schema) if body_schema else []
        example = example_for(body_schema) if body_schema else None

        path_params = [p["name"] for p in params if p.get("in") == "path"]
        examples = {p["name"]: _param_example(p) for p in params if p.get("in") == "path"}
        example_path = {name: value for name, value in examples.items() if value is not None}
        return Endpoint(
            method=method,
            path=path,
            summary=op.get("summary") or op.get("operationId") or "",
            requires_auth=requires_auth,
            required_fields=required,
            path_params=path_params,
            query_params=[p["name"] for p in params if p.get("in") == "query"],
            example_body=example,
            example_path_params=example_path,
            responses={
                code: (r.get("description") or "")[:60]
                for code, r in op.get("responses", {}).items()
            },
        )


def _segments(path: str) -> list[str]:
    return [s for s in path.split("?")[0].strip().split("/") if s]


def _match_segments(template: list[str], given: list[str]) -> tuple[dict, bool, int] | None:
    """Match path segments against a template. Returns (params, full match, literal count).

    A shorter path may match the end of the template ("/checkout" for "/api/checkout"),
    as long as at least one literal segment matches.
    """
    full = len(given) == len(template)
    if not given or len(given) > len(template):
        return None
    params, literals = {}, 0
    for tmpl, seg in zip(template[len(template) - len(given) :], given):
        if tmpl.startswith("{") and tmpl.endswith("}"):
            params[tmpl[1:-1]] = unquote(seg)
        elif tmpl == seg:
            literals += 1
        else:
            return None
    if not full and literals == 0:
        return None
    # A template placeholder given literally ("/api/orders/{order_id}") is not a value.
    params = {k: v for k, v in params.items() if v != "{" + k + "}"}
    return params, full, literals


def _param_example(param: dict) -> str | None:
    schema = param.get("schema") or {}
    for value in (param.get("example"), schema.get("example")):
        if value is not None:
            return str(value)
    for examples in (param.get("examples"), schema.get("examples")):
        if isinstance(examples, list) and examples:
            return str(examples[0])
        if isinstance(examples, dict) and examples:
            first = next(iter(examples.values()))
            return str(first.get("value") if isinstance(first, dict) else first)
    return None


def _merge_all_of(schema: dict) -> dict:
    if "allOf" in schema:
        merged: dict = {"type": "object", "properties": {}, "required": []}
        for part in schema["allOf"]:
            part = _merge_all_of(part)
            merged["properties"].update(part.get("properties", {}))
            merged["required"] += part.get("required", [])
        return merged
    if "anyOf" in schema or "oneOf" in schema:
        options = [
            s for s in schema.get("anyOf", schema.get("oneOf", [])) if s.get("type") != "null"
        ]
        base = {k: v for k, v in schema.items() if k not in ("anyOf", "oneOf")}
        return {**_merge_all_of(options[0]), **base} if options else base
    return schema


def _required_paths(schema: dict, prefix: str = "") -> list[str]:
    schema = _merge_all_of(schema)
    out = []
    for name in schema.get("required", []):
        dotted = f"{prefix}{name}"
        out.append(dotted)
        child = schema.get("properties", {}).get(name, {})
        if _merge_all_of(child).get("type") == "object" or "properties" in _merge_all_of(child):
            out += _required_paths(child, dotted + ".")
    return out


def example_for(schema: dict | None) -> Any:
    """Build a plausible example value from a JSON schema, preferring the spec's own examples."""
    if not schema:
        return None
    schema = _merge_all_of(schema)
    for key in ("example", "default"):
        if key in schema and schema[key] is not None:
            return schema[key]
    if schema.get("examples"):
        examples = schema["examples"]
        return examples[0] if isinstance(examples, list) else next(iter(examples.values()))
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        props = schema.get("properties", {})
        required = set(schema.get("required", props.keys()))
        return {k: example_for(v) for k, v in props.items() if k in required}
    if kind == "array":
        item = example_for(schema.get("items", {}))
        return [item] if item is not None else []
    if kind == "integer":
        return max(schema.get("minimum", 1), 1)
    if kind == "number":
        return 1.0
    if kind == "boolean":
        return True
    fmt = schema.get("format", "")
    return {"email": "dev@example.com", "date": "2030-01-01", "uuid": str(_UUID)}.get(fmt, "test")


_UUID = "00000000-0000-4000-8000-000000000000"
