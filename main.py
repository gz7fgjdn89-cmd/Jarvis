#!/usr/bin/env python3
"""Blueprint entry point — Phase 1 core brain CLI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Allow `python main.py` from a fresh clone before editable install.
_SRC = Path(__file__).resolve().parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))


def cmd_check(args: argparse.Namespace) -> int:
    from jarvis.system_check import format_report, print_report_json, run_system_check

    report = run_system_check()
    if args.json:
        print(print_report_json(report))
    else:
        print(format_report(report))
    return 0 if report.ok else 1


def cmd_chat(args: argparse.Namespace) -> int:
    from jarvis.core.orchestrator import BrainOrchestrator

    orch = BrainOrchestrator()
    force = args.intent
    turn = orch.chat(args.message, force_intent=force)
    if args.json:
        print(
            json.dumps(
                {
                    "ok": turn.ok,
                    "intent": turn.intent,
                    "lane": turn.lane,
                    "engine": turn.engine,
                    "model": turn.model,
                    "reason": turn.reason,
                    "text": turn.text,
                },
                indent=2,
            )
        )
    else:
        print(f"intent={turn.intent} lane={turn.lane} engine={turn.engine} model={turn.model}")
        print(f"reason={turn.reason}")
        print(turn.text)
    return 0 if turn.ok else 1


def cmd_repl(_: argparse.Namespace) -> int:
    from jarvis.core.orchestrator import BrainOrchestrator

    orch = BrainOrchestrator()
    print("Jarvis Phase 1 brain (Ctrl+C to exit). Simple chat stays local.")
    while True:
        try:
            line = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line.lower() in {"exit", "quit"}:
            return 0
        turn = orch.chat(line)
        print(f"[{turn.lane}/{turn.engine}/{turn.model}] {turn.text}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="main.py",
        description="Jarvis Phase 1 — local Qwen2.5-7B brain + Grok 4.7 router",
    )
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="Probe Ollama (:11434) and LM Studio (:1234/v1)")
    c.add_argument("--json", action="store_true", help="Machine-readable output")
    c.set_defaults(func=cmd_check)

    ch = sub.add_parser("chat", help="One-shot chat through BrainOrchestrator")
    ch.add_argument("message", help="User message")
    ch.add_argument(
        "--intent",
        choices=["simple_chat", "complex_code", "deep_reasoning"],
        default=None,
        help="Force intent classification",
    )
    ch.add_argument("--json", action="store_true")
    ch.set_defaults(func=cmd_chat)

    r = sub.add_parser("repl", help="Interactive local-first chat loop")
    r.set_defaults(func=cmd_repl)

    return p


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
