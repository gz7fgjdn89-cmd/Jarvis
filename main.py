#!/usr/bin/env python3
"""Blueprint entry point — Phase 1–2 brain + live web search CLI."""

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

    from jarvis.core.task_progress import attach_cli_progress_printer

    attach_cli_progress_printer()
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
                    "search_provider": turn.search_provider,
                    "search_hits": turn.search_hits,
                    "screenshot_path": turn.screenshot_path,
                    "novnc_url": turn.novnc_url,
                },
                indent=2,
            )
        )
    else:
        print(f"intent={turn.intent} lane={turn.lane} engine={turn.engine} model={turn.model}")
        print(f"reason={turn.reason}")
        if turn.search_provider:
            print(f"search_provider={turn.search_provider} hits={len(turn.search_hits)}")
        if turn.novnc_url:
            print(f"novnc_url={turn.novnc_url}")
        if turn.screenshot_path:
            print(f"screenshot={turn.screenshot_path}")
        print(turn.text)
    return 0 if turn.ok else 1


def cmd_search(args: argparse.Namespace) -> int:
    """Raw web search (no LLM) — SearXNG or DuckDuckGo fallback."""
    from jarvis.tools.web_search import WebSearchTool

    tool = WebSearchTool()
    result = tool.search(args.query, max_results=args.max_results)
    if args.json:
        print(
            json.dumps(
                {
                    "ok": result.ok,
                    "query": result.query,
                    "provider": result.provider,
                    "hits": result.hits,
                    "summary": result.summary,
                },
                indent=2,
            )
        )
    else:
        print(f"ok={result.ok} provider={result.provider or 'none'} query={result.query!r}")
        print(result.summary)
    return 0 if result.ok else 1


def cmd_memory(args: argparse.Namespace) -> int:
    from jarvis.cli import cmd_memory as jarvis_cmd_memory

    return jarvis_cmd_memory(args)


def cmd_repl(_: argparse.Namespace) -> int:
    from jarvis.core.orchestrator import BrainOrchestrator

    orch = BrainOrchestrator()
    print("Jarvis Phase 2 brain (Ctrl+C to exit). Try: search for …")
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
        description="Jarvis Phase 1–2 — local brain + web search + Grok 4.7 router",
    )
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="Probe Ollama (:11434) and LM Studio (:1234/v1)")
    c.add_argument("--json", action="store_true", help="Machine-readable output")
    c.set_defaults(func=cmd_check)

    ch = sub.add_parser("chat", help="One-shot chat through BrainOrchestrator")
    ch.add_argument("message", help="User message")
    ch.add_argument(
        "--intent",
        choices=["simple_chat", "complex_code", "deep_reasoning", "web_search", "desktop"],
        default=None,
        help="Force intent classification",
    )
    ch.add_argument("--json", action="store_true")
    ch.set_defaults(func=cmd_chat)

    s = sub.add_parser("search", help="Live web search (SearXNG / DuckDuckGo; no LLM)")
    s.add_argument("query", help="Search query")
    s.add_argument("--max-results", type=int, default=None)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_search)

    r = sub.add_parser("repl", help="Interactive local-first chat loop")
    r.set_defaults(func=cmd_repl)

    mem = sub.add_parser("memory", help="List / add / forget lasting local memories")
    mem_sub = mem.add_subparsers(dest="memory_action", required=True)
    mem_list = mem_sub.add_parser("list", help="Show stored memories")
    mem_list.set_defaults(func=cmd_memory)
    mem_add = mem_sub.add_parser("add", help="Store a durable fact")
    mem_add.add_argument("text")
    mem_add.set_defaults(func=cmd_memory)
    mem_forget = mem_sub.add_parser("forget", help="Drop a memory by id or words")
    mem_forget.add_argument("query")
    mem_forget.set_defaults(func=cmd_memory)
    mem_path = mem_sub.add_parser("path", help="Print the on-disk store path")
    mem_path.set_defaults(func=cmd_memory)

    return p


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
