"""Streamlit factory floor: run the line live, or replay a finished run from its event log.

uv run streamlit run app.py
"""

from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

from factory import BLUEPRINT, RUNS_DIR, run_factory
from models import REASONING, STYLESHEET, label
from sandbox import SandboxUnavailable, mode

HERE = Path(__file__).parent
SEEDS = {p.stem.replace("_", " "): p for p in sorted((HERE / "seeds").glob("*.md"))}
ICON = {
    "idle": ":gray[waiting]",
    "running": ":blue[running]",
    "done": ":green[done]",
    "failed": ":red[failed]",
    "loop": ":orange[loop]",
}

st.set_page_config(page_title="Software Factory", page_icon=":material/factory:", layout="wide")


# --- state: a reducer over the factory's events, shared by live runs and replays ---------------


def new_state() -> dict:
    return {
        "stations": {s.name: {"status": "idle", "detail": "", "round": None} for s in BLUEPRINT},
        "rounds": [],
        "verdicts": [],
        "notes": [],
        "tools": [],
        "cost": 0.0,
        "status": "idle",
        "run_dir": None,
    }


def apply(state: dict, e: dict) -> dict:
    state["cost"] = e.get("cost", state["cost"])
    kind = e["type"]
    if kind == "start":
        state["run_dir"] = e["run_dir"]
        state["status"] = "running"
    elif kind == "round":
        for name in ("build", "checks", "validate", "judge", "gate"):
            state["stations"][name].update(status="idle", detail="")
    elif kind == "station":
        state["stations"][e["station"]].update(status=e["status"], detail=e.get("detail", ""), round=e.get("round"))
        if e["station"] == "judge" and e["status"] == "done":
            state["verdicts"] = e.get("verdicts", [])
            passed = sum(v["satisfied"] for v in state["verdicts"] if not v["bad_scenario"])
            valid = sum(not v["bad_scenario"] for v in state["verdicts"]) or 1
            sealed = [v for v in state["verdicts"] if v["sealed"] and not v["bad_scenario"]]
            state["rounds"].append(
                {
                    "round": e["round"],
                    "satisfaction": passed / valid,
                    "sealed": (sum(v["satisfied"] for v in sealed) / len(sealed)) if sealed else 0.0,
                    "cost": e["cost"],
                }
            )
        if e.get("notes"):
            state["notes"].append((e.get("round"), e["notes"]))
    elif kind == "tool":
        state["tools"].append(e["detail"])
    elif kind == "end":
        state["status"] = e["status"]
    return state


# --- rendering ----------------------------------------------------------------------------------


def render_board(state: dict) -> None:
    cols = st.columns(len(BLUEPRINT))
    for col, s in zip(cols, BLUEPRINT):
        info = state["stations"][s.name]
        with col.container(border=True):
            kind = ":orange[agent]" if s.kind == "agent" else ":gray[code]"
            st.markdown(f"**{s.name}**  \n{kind}")
            st.caption(label(s.model) if s.model else "no model")
            st.markdown(ICON.get(info["status"], info["status"]))
            if info["detail"]:
                st.caption(info["detail"])


def render_summary(state: dict) -> None:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Status", state["status"])
    c2.metric("Rounds", len(state["rounds"]))
    last = state["rounds"][-1] if state["rounds"] else None
    c3.metric("Satisfaction", f"{last['satisfaction']:.2f}" if last else "-")
    c4.metric("Spend", f"${state['cost']:.4f}")


def render_details(state: dict) -> None:
    run_dir = Path(state["run_dir"]) if state["run_dir"] else None
    tabs = st.tabs(["Scenarios", "Rounds", "QA notes", "Spec", "Code", "Spend", "Build log"])
    with tabs[0]:
        if state["verdicts"]:
            st.dataframe(
                [
                    {
                        "id": v["id"],
                        "scenario": v["title"],
                        "sealed": "yes" if v["sealed"] else "",
                        "verdict": "flagged" if v["bad_scenario"] else ("pass" if v["satisfied"] else "fail"),
                        "satisfaction": round(v["satisfaction"], 2),
                        "judge says": v["reason"],
                    }
                    for v in state["verdicts"]
                ],
                hide_index=True,
                width="stretch",
                height=44 + 35 * len(state["verdicts"]),
                column_config={"judge says": st.column_config.TextColumn(width="large")},
            )
            st.caption(
                "Sealed scenarios count toward the score but never become feedback for the builder. "
                "Flagged scenarios contradicted the spec, so they're left out of the score."
            )
        else:
            st.caption("No verdicts yet.")
    with tabs[1]:
        if state["rounds"]:
            st.line_chart({"satisfaction": [r["satisfaction"] for r in state["rounds"]]}, height=220)
            st.dataframe(state["rounds"], hide_index=True, width="stretch")
    with tabs[2]:
        for rnd, notes in state["notes"]:
            st.markdown(f"**After round {rnd}**")
            st.code(notes, language=None, wrap_lines=True)
        if not state["notes"]:
            st.caption("No QA notes sent back yet.")
    with tabs[3]:
        if run_dir and (run_dir / "SPEC.md").exists():
            st.markdown((run_dir / "SPEC.md").read_text())
    with tabs[4]:
        ws = run_dir / "workspace" if run_dir else None
        if ws and ws.exists():
            files = [f for f in sorted(ws.rglob("*.py")) if "__pycache__" not in f.parts]
            for f in files:
                with st.expander(str(f.relative_to(ws)), expanded=f.name == "app.py"):
                    st.code(f.read_text(), language="python")
    with tabs[5]:
        ledger = run_dir / "state.json" if run_dir else None
        if ledger and ledger.exists():
            rows = json.loads(ledger.read_text()).get("ledger", {})
            st.dataframe(
                [
                    {"station": k, "model": label(v["model"]), "calls": v["calls"], "input": v["input"],
                     "cached": v["cached"], "output": v["output"], "cost": round(v["cost"], 4)}
                    for k, v in rows.items()
                ],
                hide_index=True,
                width="stretch",
            )  # fmt: skip
    with tabs[6]:
        st.code("\n".join(state["tools"][-200:]) or "(nothing yet)", language=None)


# --- page ---------------------------------------------------------------------------------------

st.title("Software Factory")
st.caption(
    "Seed in, tested program out. Agents write the spec, the hidden scenarios and the code; "
    "a judge scores what the program actually did. Running on Nebius Token Factory."
)

with st.sidebar:
    view = st.radio("Mode", ["Run the factory", "Replay a run"], horizontal=True)
    if view == "Run the factory":
        choice = st.selectbox("Seed", list(SEEDS))
        seed = st.text_area("Seed text", SEEDS[choice].read_text(), height=260)
        target = st.slider("Ship at satisfaction", 0.5, 1.0, 0.9, 0.05)
        rounds = st.slider("Max rounds", 1, 5, 3)
        n_scenarios = st.slider("Hidden scenarios", 4, 16, 10)
        go = st.button("Run the line", type="primary", width="stretch")
    else:
        runs = sorted([p for p in RUNS_DIR.glob("*") if (p / "events.jsonl").exists()], reverse=True)
        picked = st.selectbox("Run", runs, format_func=lambda p: p.name) if runs else None
        go = False
    st.divider()
    st.markdown("**Model stylesheet**")
    for station, model in STYLESHEET.items():
        st.caption(f"{station}: {label(model)} (reasoning {REASONING.get(station, 'default')})")
    st.markdown("**Sandbox**")
    try:
        st.caption(f"Model-written code runs in the {mode()} sandbox.")
    except SandboxUnavailable as e:
        st.error(str(e))

state = new_state()
summary, board, details = st.empty(), st.empty(), st.container()

if view == "Replay a run" and picked:
    for line in (picked / "events.jsonl").read_text().splitlines():
        apply(state, json.loads(line))
    with summary.container():
        render_summary(state)
    with board.container():
        render_board(state)
    with details:
        render_details(state)
elif view == "Run the factory" and go:

    def on_event(e: dict) -> None:
        apply(state, e)
        if e["type"] == "tool" and len(state["tools"]) % 3:
            return  # redraw on every third tool call to keep the page responsive
        with summary.container():
            render_summary(state)
        with board.container():
            render_board(state)

    try:
        with st.spinner("The line is running. A full run takes a few minutes."):
            run_factory(seed, target=target, max_rounds=rounds, n_scenarios=n_scenarios, on_event=on_event)
    except Exception as e:  # noqa: BLE001 - show any station failure on the page instead of a stack trace
        st.error(f"The line stopped: {e}")
    with details:
        render_details(state)
else:
    with board.container():
        render_board(state)
    st.info("Pick a seed and press **Run the line**, or replay a finished run.")
