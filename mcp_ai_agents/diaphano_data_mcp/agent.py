#!/usr/bin/env python3
"""Diaphano Data MCP Server & Live CLI Agent Example.

Connects MCP-compatible clients (Claude Desktop, Cursor, or custom hosts) and
command-line scripts to live structured datasets via the Diaphano API:
  - /api/v1/spreads  (Polymarket x Kalshi matched prediction-market spreads)
  - /api/v1/insiders (SEC Form 4 insider transactions)
  - /api/v1/rfps     (Active SAM.gov federal RFPs / solicitations)
  - /api/v1/yc       (Y Combinator company directory)

No API key is required for the free tier (up to 15 rows per endpoint).
Set ``DIAPHANO_API_KEY`` (sent via ``X-API-Key``) to unlock up to 500 rows.

Usage:
  python agent.py                    # Query all 4 live endpoints (stdlib only)
  python agent.py --dataset spreads  # Query a single dataset
  python agent.py --mcp              # Run as a stdio MCP server (requires mcp)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


DEFAULT_API_BASE = "https://diaphano.us/api/v1"
USER_AGENT = "diaphano-data-mcp-example/1.0 (+https://diaphano.us/api/)"


def load_dotenv(path: Path) -> None:
    """Minimal stdlib .env loader; never overrides existing env vars."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _api_base() -> str:
    return (os.environ.get("DIAPHANO_API_BASE") or DEFAULT_API_BASE).rstrip("/")


def _clamp_limit(limit: int) -> int:
    has_key = bool(os.environ.get("DIAPHANO_API_KEY", "").strip())
    max_rows = 500 if has_key else 15
    return max(1, min(int(limit), max_rows))


def api_get(endpoint: str, params: dict[str, Any] | None = None, timeout: int = 15) -> dict[str, Any]:
    """Perform a GET request against the Diaphano v1 JSON API."""
    clean_params = {
        k: v for k, v in (params or {}).items() if v is not None and str(v).strip() != ""
    }
    query = urllib.parse.urlencode(clean_params)
    url = f"{_api_base()}/{endpoint.lstrip('/')}"
    if query:
        url = f"{url}?{query}"

    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    api_key = os.environ.get("DIAPHANO_API_KEY", "").strip()
    if api_key:
        headers["X-API-Key"] = api_key

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_spreads(limit: int = 5) -> dict[str, Any]:
    """Fetch live matched Polymarket vs Kalshi spreads with Kalshi taker fees."""
    return api_get("spreads", {"limit": _clamp_limit(limit)})


def fetch_insiders(
    limit: int = 5,
    code: str = "",
    ticker: str = "",
    min_value: float | None = None,
) -> dict[str, Any]:
    """Fetch recent SEC Form 4 insider transactions."""
    return api_get(
        "insiders",
        {
            "limit": _clamp_limit(limit),
            "code": code.upper().strip(),
            "ticker": ticker.upper().strip(),
            "min_value": min_value,
        },
    )


def fetch_rfps(
    limit: int = 5,
    q: str = "",
    naics: str = "",
    set_aside: str = "",
) -> dict[str, Any]:
    """Search active SAM.gov federal contract solicitations and RFPs."""
    return api_get(
        "rfps",
        {
            "limit": _clamp_limit(limit),
            "q": q.strip(),
            "naics": naics.strip(),
            "set_aside": set_aside.strip(),
        },
    )


def fetch_yc(
    limit: int = 5,
    q: str = "",
    batch: str = "",
    hiring: bool | None = None,
) -> dict[str, Any]:
    """Search the Y Combinator company directory."""
    hiring_param = ""
    if hiring is True:
        hiring_param = "1"
    elif hiring is False:
        hiring_param = "0"
    return api_get(
        "yc",
        {
            "limit": _clamp_limit(limit),
            "q": q.strip(),
            "batch": batch.strip(),
            "hiring": hiring_param,
        },
    )


def build_mcp_server() -> Any:
    """Create and configure the FastMCP server with 4 live data tools."""
    from mcp.server.fastmcp import FastMCP  # imported lazily so CLI works stdlib-only

    mcp = FastMCP("diaphano-data")

    @mcp.tool()
    def get_prediction_spreads(limit: int = 10) -> dict[str, Any]:
        """Fetch live Polymarket vs Kalshi matched spreads and fee-adjusted net edge.

        Args:
            limit: Number of pairs to return (up to 15 free tier, 500 with DIAPHANO_API_KEY).
        """
        return fetch_spreads(limit=limit)

    @mcp.tool()
    def get_sec_insiders(
        limit: int = 10,
        code: str = "",
        ticker: str = "",
        min_value: float | None = None,
    ) -> dict[str, Any]:
        """Fetch recent SEC Form 4 insider filings.

        Args:
            limit: Number of filings to return (up to 15 free tier, 500 with DIAPHANO_API_KEY).
            code: Optional transaction code filter (e.g. 'P' for purchase, 'S' for sale).
            ticker: Optional stock ticker symbol (e.g. 'NVDA').
            min_value: Optional minimum transaction value in USD.
        """
        return fetch_insiders(limit=limit, code=code, ticker=ticker, min_value=min_value)

    @mcp.tool()
    def search_federal_rfps(
        q: str = "",
        naics: str = "",
        set_aside: str = "",
        limit: int = 10,
    ) -> dict[str, Any]:
        """Search active SAM.gov federal RFPs and contract solicitations.

        Args:
            q: Keyword search across title, agency, and summary.
            naics: Optional NAICS code filter.
            set_aside: Optional small-business set-aside filter.
            limit: Number of notices to return (up to 15 free tier, 500 with DIAPHANO_API_KEY).
        """
        return fetch_rfps(limit=limit, q=q, naics=naics, set_aside=set_aside)

    @mcp.tool()
    def search_yc_companies(
        q: str = "",
        batch: str = "",
        hiring: bool | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Search the Y Combinator company directory.

        Args:
            q: Keyword search across company name, one-liner, industries, and tags.
            batch: Optional batch filter (e.g. 'Winter 2025', 'Summer 2024').
            hiring: Optional filter for companies actively hiring (True/False).
            limit: Number of companies to return (up to 15 free tier, 500 with DIAPHANO_API_KEY).
        """
        return fetch_yc(limit=limit, q=q, batch=batch, hiring=hiring)

    return mcp


def _trunc(text: Any, width: int = 64) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= width else s[: width - 1] + "…"


def print_dataset_summary(name: str, payload: dict[str, Any]) -> None:
    """Print a concise human-readable summary for a single API response."""
    items = payload.get("items") or []
    tier = payload.get("tier", "free")
    returned = payload.get("returned", len(items))
    total = payload.get("total_available", returned)
    print(f"=== {name.upper()} (tier={tier}, returned={returned}/{total}) ===")

    if not items:
        print("  (no matching records)\n")
        return

    if name == "spreads":
        for row in items:
            kalshi = row.get("kalshi") or {}
            ticker = kalshi.get("ticker") or row.get("pairId")
            net = row.get("netArbPts")
            gross = row.get("executableArbPts")
            fee = row.get("kalshiFeeCents")
            conf = row.get("confidence")
            print(
                f"  - {ticker} | conf={conf} | gross={gross}c fee={fee}c net={net}c | "
                f"{row.get('arbStrategy')}"
            )
    elif name == "insiders":
        for row in items:
            val = row.get("value_usd")
            val_str = f"${val:,.0f}" if isinstance(val, (int, float)) else "n/a"
            print(
                f"  - {row.get('filing_date')} | {row.get('ticker')} ({row.get('tx_code')}) | "
                f"{row.get('owner_name')} ({_trunc(row.get('owner_role'), 28)}) | {val_str}"
            )
    elif name == "rfps":
        for row in items:
            print(
                f"  - {row.get('posted_date')} -> due {row.get('response_deadline') or 'n/a'} | "
                f"{row.get('solicitation_number') or row.get('notice_id')} | "
                f"{_trunc(row.get('agency'), 26)} | {_trunc(row.get('title'), 52)}"
            )
    elif name == "yc":
        for row in items:
            hiring = "hiring" if row.get("is_hiring") else "not hiring"
            print(
                f"  - {row.get('name')} ({row.get('batch')}, {row.get('status')}, "
                f"team={row.get('team_size')}, {hiring}) — {_trunc(row.get('one_liner'), 52)}"
            )
    print("")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Diaphano Data MCP server and live CLI query example."
    )
    parser.add_argument(
        "--mcp",
        action="store_true",
        help="Run as a stdio MCP server (requires the `mcp` package).",
    )
    parser.add_argument(
        "--dataset",
        choices=("all", "spreads", "insiders", "rfps", "yc"),
        default="all",
        help="Dataset to query in CLI mode (default: all).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=3,
        help="Rows per dataset in CLI mode (default: 3; max 15 free / 500 with API key).",
    )
    parser.add_argument("--q", default="", help="Optional keyword filter for rfps/yc.")
    parser.add_argument("--ticker", default="", help="Optional ticker filter for insiders.")
    parser.add_argument("--code", default="", help="Optional Form 4 tx_code filter (e.g. P or S).")
    parser.add_argument("--batch", default="", help="Optional YC batch filter (e.g. 'Summer 2013').")
    parser.add_argument(
        "--hiring",
        choices=("true", "false"),
        default=None,
        help="Optional YC hiring filter.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print raw JSON output in CLI mode.",
    )
    return parser.parse_args()


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent / ".env")
    args = parse_args()

    if args.mcp:
        mcp = build_mcp_server()
        mcp.run(transport="stdio")
        return 0

    hiring_bool = None
    if args.hiring == "true":
        hiring_bool = True
    elif args.hiring == "false":
        hiring_bool = False

    targets = (
        ("spreads", "insiders", "rfps", "yc")
        if args.dataset == "all"
        else (args.dataset,)
    )
    outputs: dict[str, Any] = {}

    for name in targets:
        try:
            if name == "spreads":
                data = fetch_spreads(limit=args.limit)
            elif name == "insiders":
                data = fetch_insiders(
                    limit=args.limit, code=args.code, ticker=args.ticker
                )
            elif name == "rfps":
                data = fetch_rfps(limit=args.limit, q=args.q)
            else:
                data = fetch_yc(
                    limit=args.limit, q=args.q, batch=args.batch, hiring=hiring_bool
                )
            outputs[name] = data
        except urllib.error.HTTPError as exc:
            print(f"[error] {name}: HTTP {exc.code} {exc.reason}", file=sys.stderr)
            return 1
        except urllib.error.URLError as exc:
            print(f"[error] {name}: network error {exc.reason}", file=sys.stderr)
            return 1

    if args.json:
        print(json.dumps(outputs if args.dataset == "all" else outputs[args.dataset], indent=2))
    else:
        for name in targets:
            print_dataset_summary(name, outputs[name])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
