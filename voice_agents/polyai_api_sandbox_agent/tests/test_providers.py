"""Two calls in one worker process must not close each other's Dialog-RSN-1 connection."""

import asyncio
import threading

import providers


def test_ending_one_call_keeps_the_other_connection_open():
    sessions: dict[str, object] = {}
    created = threading.Barrier(2, timeout=10)  # fail, don't hang, if one call breaks
    a_closed = threading.Event()
    results: dict[str, bool] = {}

    def call(name: str) -> None:
        async def run() -> None:
            sessions[name] = providers._polyai_http_session()
            created.wait()  # both calls have a live session
            if name == "A":
                await providers.aclose()  # call A ends
                a_closed.set()
            else:
                a_closed.wait(timeout=10)
                results["B open after A ended"] = not sessions["B"].closed
                await providers.aclose()
            results[f"{name} closed by its own cleanup"] = sessions[name].closed

        asyncio.run(run())

    threads = [threading.Thread(target=call, args=(n,), daemon=True) for n in ("A", "B")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert results == {
        "A closed by its own cleanup": True,
        "B open after A ended": True,
        "B closed by its own cleanup": True,
    }
    assert providers._sessions == {}  # nothing left behind


def test_one_call_cleans_up_after_itself():
    async def run() -> bool:
        session = providers._polyai_http_session()
        await providers.aclose()
        return session.closed

    assert asyncio.run(run()) is True
    assert providers._sessions == {}
