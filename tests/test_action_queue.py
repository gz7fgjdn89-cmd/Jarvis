import threading
import time

from jarvis.desktop.action_queue import ActionQueue


def test_action_queue_serializes_jobs():
    q = ActionQueue(name="test-serial")
    order: list[str] = []
    done = threading.Event()

    def slow_a() -> str:
        order.append("a-start")
        time.sleep(0.05)
        order.append("a-end")
        return "a"

    def b() -> str:
        order.append("b")
        return "b"

    q.submit("turn", slow_a)
    q.submit("turn", b, on_done=lambda _r: done.set())
    assert done.wait(2.0)
    # b must not start until a finishes
    assert order == ["a-start", "a-end", "b"]
    q.close()


def test_action_queue_coalesce_keeps_latest():
    q = ActionQueue(name="test-coalesce")
    seen: list[str] = []
    gate = threading.Event()
    done = threading.Event()

    def blocker() -> str:
        gate.wait(2.0)
        return "block"

    def make(label: str):
        def job() -> str:
            seen.append(label)
            return label

        return job

    q.submit("turn", blocker)
    q.submit("turn", make("old"), coalesce_key="turn")
    q.submit("turn", make("new"), coalesce_key="turn", on_done=lambda _r: done.set())
    gate.set()
    assert done.wait(2.0)
    time.sleep(0.05)
    assert "new" in seen
    assert "old" not in seen
    q.close()


def test_action_queue_reject_if_kinds():
    q = ActionQueue(name="test-reject")
    started = threading.Event()
    release = threading.Event()

    def hold() -> str:
        started.set()
        release.wait(2.0)
        return "held"

    q.submit("update", hold)
    assert started.wait(1.0)
    rejected = q.submit(
        "turn",
        lambda: "nope",
        reject_if_kinds=("update",),
    )
    assert rejected["accepted"] is False
    assert rejected.get("busy") is True
    release.set()
    time.sleep(0.05)
    q.close()
