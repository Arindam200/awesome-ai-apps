# DexPaprika DeFi Agent

> An agent that answers on-chain DEX questions (token prices, liquidity pools, OHLCV history) by calling the keyless DexPaprika MCP server.

Ask it things like "what are the top WETH pools on Ethereum by volume?" or "what is PEPE trading at, and on which chain?" and it works out which DexPaprika tools to call and reads the answer back. DexPaprika works without a key, so the only credential you need to start is your Nebius key.

## Features

- **No key to start.** DexPaprika answers keyless, with no signup. Keyless calls are rate limited per IP, and an optional free key raises the limits (see [Keyless limits](#keyless-limits)).
- **Real DEX market data.** Token search, pool discovery, current prices, and recent pool OHLCV across the chains DexPaprika covers.
- **MCP over stdio.** The agent loads the DexPaprika MCP server (`npx -y dexpaprika-mcp@2.9.6`) as its toolset, so there is no custom tool wiring to maintain.
- **Ask your own question.** Pass a question as a command-line argument, or run with no arguments for a default query.

## Tech Stack

- **Python** with `asyncio`
- **LangChain / LangGraph** for the ReAct agent loop (`create_react_agent`)
- **langchain-mcp-adapters** to load the MCP server's tools
- **DexPaprika MCP** (`dexpaprika-mcp` 2.9.6) as the data source
- **Nebius Token Factory** (`openai/gpt-oss-120b` by default) for the model

## Workflow

The agent opens one persistent connection to the DexPaprika MCP server over stdio, loads its tools, and runs a standard ReAct loop. It resolves a token name or symbol to a contract address with `search` first, then calls the pool and price tools, and writes a plain-language answer.

## Getting Started

### Prerequisites

- Python 3.10+
- [Node.js](https://nodejs.org) (the DexPaprika MCP server runs through `npx`)
- A [Nebius Token Factory API key](https://tokenfactory.nebius.com/project/api-keys)

### Environment Variables

Copy `.env.example` to `.env` and add your key:

```env
NEBIUS_API_KEY="your_nebius_api_key"

# Optional, defaults to openai/gpt-oss-120b:
# NEBIUS_MODEL="Qwen/Qwen3-30B-A3B-Instruct-2507"

# Optional, raises DexPaprika's keyless limits:
# DEXPAPRIKA_API_KEY="your_dexpaprika_key"
```

The DexPaprika side runs without a key. If you set `DEXPAPRIKA_API_KEY`, the agent passes it to the MCP server.

### Installation

```bash
git clone https://github.com/Arindam200/awesome-ai-apps.git
cd awesome-ai-apps/mcp_ai_agents/dexpaprika_defi_agent

python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

## Usage

Run the default question:

```bash
python main.py
```

Or ask your own:

```bash
python main.py "Which DEX has the most liquid WETH/USDC pool on Ethereum, and what is its 24h volume?"
```

Sample run:

```text
Question: What are the top 3 WETH liquidity pools on Ethereum by 24h volume, and what DEX is each on? Also give WETH's current USD price.

(agent made 3 DexPaprika tool call(s))

The top 3 WETH liquidity pools on Ethereum by 24h volume are:
1. Uniswap V3, WETH/USDC 0.05%, 24h volume $115,546,896.64
2. Uniswap V3, WETH/USDC 0.3%, 24h volume $30,334,025.60
3. Curve, WETH/stETH, 24h volume $14,129,442.68
WETH's current price is about $1,922.39.
```

(Numbers are live, so your run will differ.)

The first run downloads the DexPaprika MCP server through `npx`, so give it a few extra seconds.

## Keyless limits

- Keyless calls are rate limited per IP. A free key from [console.dexpaprika.com](https://console.dexpaprika.com) raises the rate and the monthly quota. Current numbers are on the [pricing page](https://dexpaprika.com/api/pricing).
- Pool OHLCV without a key covers the last 24 hours at `1h` candles and longer. A free key opens 7 days at `10m` and longer. See [OHLCV limits by plan](https://docs.dexpaprika.com/knowledge-base/rate-limits#ohlcv-limits-by-plan).
- Token-level OHLCV (`getTokenOHLCV`, candles across every pool of a token) needs a paid Dev or Pro plan. Keyless and free keys get 403; use pool candles (`getPoolOHLCV`) on the token's most liquid pool instead.
- Paging past the first page of a search result needs a key.

## Notes

- The MCP server is pinned to `dexpaprika-mcp@2.9.6`, the version this example was tested against. Its tools require a short `rationale` argument on every call; the model fills it in from the tool schema.
- A capable model handles the multi-step pool queries reliably. Very small models sometimes send numeric arguments (like a result limit) as strings, which the MCP rejects, so they can stall. Set `NEBIUS_MODEL` to switch.
- More on the data source: [DexPaprika API docs](https://docs.dexpaprika.com) and the [MCP server](https://github.com/coinpaprika/dexpaprika-mcp).
