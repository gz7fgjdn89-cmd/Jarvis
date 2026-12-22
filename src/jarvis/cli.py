from __future__ import annotations

import argparse
import logging
import sys
from typing import Any

from jarvis.arm.sim import SimulatedArm
from jarvis.capture.screen import build_capture_provider, target_from_config
from jarvis.config import load_configs
from jarvis.core.types import SkillCommand, SkillName
from jarvis.routing.policy import RoutingOrchestrator
from jarvis.state.audit import AuditLog
from jarvis.tools.vm_controller import VmActionResult, VmController

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("jarvis.cli")


def cmd_smoke(_: argparse.Namespace) -> int:
    """End-to-end stub path — no GPU, display, or API keys required."""
    cfgs = load_configs()
    audit = AuditLog()

    capture = build_capture_provider(cfgs["capture"])
    target = target_from_config(cfgs["capture"])
    packet = capture.capture(target)
    audit.record(
        "capture",
        {
            "source": packet.source,
            "path": str(packet.image_path),
            "note": packet.note,
            "target_mode": target.mode,
        },
    )
    print(f"capture: {packet.source} -> {packet.image_path} (target={target.mode})")

    router = RoutingOrchestrator(cfgs["routing"])
    local_decision = router.decide(packet, workflow_id="describe")
    print(
        f"route[local-first]: lane={local_decision.lane} "
        f"confidence={local_decision.confidence:.2f} reason={local_decision.reason}"
    )
    print(f"  summary: {local_decision.summary}")
    audit.record("route", local_decision.__dict__)

    outsource = router.decide(packet, workflow_id="image_to_3d")
    print(
        f"route[outsource]: lane={outsource.lane} reason={outsource.reason}"
    )
    print(f"  summary: {outsource.summary}")
    audit.record("route_outsource", outsource.__dict__)

    # Smoke fires skills back-to-back; disable rate limit (0 = off) so soft limits still demo.
    safety = {**cfgs["safety"], "max_skill_rate_hz": 0}
    arm = SimulatedArm(safety)
    for command in (
        SkillCommand(SkillName.MOVE_TO, x=0.05, y=0.20, z=0.10),
        SkillCommand(SkillName.GRAB),
        SkillCommand(SkillName.HOLD_POSITION),
        SkillCommand(SkillName.RELEASE),
    ):
        result = arm.execute(command)
        print(f"arm: ok={result.ok} dry_run={result.dry_run} {result.message}")
        audit.record("arm", {"ok": result.ok, "message": result.message})

    # Soft-limit rejection demo
    bad = arm.execute(SkillCommand(SkillName.MOVE_TO, x=9.0, y=0.0, z=0.1))
    print(f"arm(limit check): ok={bad.ok} {bad.message}")

    from jarvis.desktop.automation import DesktopAutomation
    from jarvis.desktop.intent import parse_desktop_intent
    from jarvis.tools.vm_controller import VmController

    desk = DesktopAutomation(safety)
    desk_intent = parse_desktop_intent('type "smoke" in chrome')
    assert desk_intent is not None
    desk_result = desk.execute(desk_intent)
    print(
        f"desktop: ok={desk_result.ok} dry_run={desk_result.dry_run} "
        f"{desk_result.message}"
    )
    audit.record(
        "desktop",
        {"ok": desk_result.ok, "message": desk_result.message},
    )

    # Phase 3: sandbox status is dry/CI-safe (ok=False without Docker is fine).
    vm = VmController()
    vm_status = vm.status()
    print(
        f"sandbox: ok={vm_status.ok} hijack={vm_status.meta.get('hijack_host_desktop')} "
        f"{vm_status.message}"
    )
    audit.record("sandbox", {"ok": vm_status.ok, "message": vm_status.message})

    print("smoke OK")
    return 0


def cmd_capture(_: argparse.Namespace) -> int:
    cfgs = load_configs()
    target = target_from_config(cfgs["capture"])
    packet = build_capture_provider(cfgs["capture"]).capture(target)
    print(packet)
    return 0


def cmd_route(args: argparse.Namespace) -> int:
    cfgs = load_configs()
    target = target_from_config(cfgs["capture"])
    packet = build_capture_provider(cfgs["capture"]).capture(target)
    decision = RoutingOrchestrator(cfgs["routing"]).decide(packet, workflow_id=args.workflow)
    print(decision)
    return 0


def cmd_arm(args: argparse.Namespace) -> int:
    cfgs = load_configs()
    arm = SimulatedArm(cfgs["safety"])
    name = SkillName(args.skill)
    cmd = SkillCommand(name, x=args.x, y=args.y, z=args.z)
    result = arm.execute(cmd)
    print(result)
    return 0 if result.ok else 1


def cmd_desktop(args: argparse.Namespace) -> int:
    """GUI automation: sandboxed desktop by default; --host for gated Windows path."""
    from jarvis.desktop.automation import DesktopAutomation
    from jarvis.desktop.intent import DesktopIntent, parse_desktop_intent
    from jarvis.tools.sandbox_route import wants_host_desktop

    phrase = args.phrase
    force_host = bool(getattr(args, "host", False)) or (
        bool(phrase)
        and wants_host_desktop(phrase)
        and not getattr(args, "sandbox", False)
    )
    if not force_host:
        return _run_desktop_in_sandbox(args)

    cfgs = load_configs()
    auto = DesktopAutomation(cfgs["safety"])
    if phrase:
        intent = parse_desktop_intent(phrase)
        if intent is None:
            print(f"Could not parse desktop intent from: {phrase!r}")
            return 2
    else:
        intent = DesktopIntent(
            action=args.action,
            text=args.text,
            window_title=args.window,
            x=args.x,
            y=args.y,
            heuristic=args.heuristic,
        )
    result = auto.execute(intent, confirmed=bool(args.confirm))
    print(result)
    if result.needs_confirm:
        print("Re-run with --confirm for live input (never elevates privileges).")
        return 2
    return 0 if result.ok else 1


def _run_desktop_in_sandbox(args: argparse.Namespace) -> int:
    """Execute type/click/browse (or a free-form task) inside the sandboxed VM."""
    from jarvis.desktop.intent import DesktopIntent
    from jarvis.tools.desktop_agent import DesktopAgent
    from jarvis.tools.sandbox_route import sandbox_unavailable_prompt
    from jarvis.tools.vm_controller import VmController, parse_sandbox_command

    vm = VmController()
    phrase = args.phrase
    if phrase:
        control = parse_sandbox_command(phrase)
        if control == "start":
            result = vm.start()
            print(result)
            return 0 if result.ok else 1
        if control == "stop":
            result = vm.stop()
            print(result)
            return 0 if result.ok else 1
        if control == "status":
            result = vm.status()
            print(result)
            return 0 if result.ok else 1
        ready = vm.ensure_ready(auto_start=True)
        if not ready.ok:
            print(sandbox_unavailable_prompt(ready.message))
            return 1
        from jarvis.core.orchestrator import BrainOrchestrator

        orch = BrainOrchestrator()

        def _chat(prompt: str) -> str:
            turn = orch._chat_local(prompt, intent="desktop")
            return turn.text if turn.ok else ""

        from jarvis.core.task_progress import attach_cli_progress_printer

        attach_cli_progress_printer()
        agent = DesktopAgent(vm=vm, chat=_chat)
        # jarvis desktop forces the sandbox lane; the agent invents steps for goals.
        outcome = agent.run(phrase, goal=None)
        print(outcome.text)
        return 0 if outcome.ok else 1

    ready = vm.ensure_ready(auto_start=True)
    if not ready.ok:
        print(sandbox_unavailable_prompt(ready.message))
        return 1
    intent = DesktopIntent(
        action=args.action,
        text=args.text,
        window_title=args.window,
        x=args.x,
        y=args.y,
        heuristic=args.heuristic,
    )
    result = _vm_from_desktop_intent(vm, intent)
    print(result)
    return 0 if result.ok else 1


def _vm_from_desktop_intent(vm: VmController, intent: Any) -> VmActionResult:
    if intent.action == "click":
        if intent.x is None or intent.y is None:
            return VmActionResult(
                ok=False,
                message="sandbox click needs x,y (heuristics are host-desktop only)",
            )
        return vm.click(intent.x, intent.y)
    if intent.action == "type_text":
        return vm.type_text(intent.text or "")
    if intent.action == "search":
        # Find destination URLs with Jarvis web_search, then open those pages
        # in sandbox Chromium. Never browse a DuckDuckGo challenge page.
        q = (intent.text or "").strip()
        from jarvis.tools.desktop_agent import DesktopAgent

        agent = DesktopAgent(vm=vm, auto_start=False)
        searched = agent._search_via_web_search(q)
        first = agent._next_result_link()
        if first:
            opened = agent._open_in_browser(first)
            return VmActionResult(
                ok=opened.ok,
                message=f"sandbox browser search: {q!r} ({opened.message})",
                meta={**(searched.meta or {}), **(opened.meta or {})},
            )
        return searched
    return VmActionResult(
        ok=False,
        message=f"sandbox does not support host action {intent.action!r} yet",
    )


def cmd_sandbox(args: argparse.Namespace) -> int:
    """Phase 3 sandboxed virtual desktop (Docker + Xvfb + noVNC)."""
    import json

    from jarvis.tools.vm_controller import VmController

    from jarvis.tools.sandbox_route import sandbox_unavailable_prompt

    vm = VmController()
    action = args.sandbox_action
    if action == "start":
        result = vm.start(build=not args.no_build)
    elif action == "stop":
        result = vm.stop()
    elif action == "status":
        result = vm.status()
    else:
        ready = vm.ensure_ready(auto_start=True)
        if not ready.ok:
            print(sandbox_unavailable_prompt(ready.message))
            return 1
        if action == "screenshot":
            result = vm.screenshot(args.out)
        elif action == "click":
            result = vm.click(args.x, args.y)
        elif action == "type":
            result = vm.type_text(args.text)
        elif action == "open":
            result = vm.open_browser(args.url)
        else:
            print(f"unknown sandbox action: {action}")
            return 2

    if getattr(args, "json", False):
        print(json.dumps(result.as_dict(), indent=2))
    else:
        print(f"ok={result.ok} {result.message}")
        if result.path:
            print(f"path={result.path}")
    return 0 if result.ok else 1


def cmd_ui(_: argparse.Namespace) -> int:
    from jarvis.desktop.app import run_desktop

    return run_desktop()


def cmd_speak(args: argparse.Namespace) -> int:
    from jarvis.desktop.speech import SpeechIO

    cfgs = load_configs()
    result = SpeechIO(cfgs.get("speech")).speak(args.text)
    print(result)
    return 0 if result.get("ok") else 1


def cmd_install_shortcut(_: argparse.Namespace) -> int:
    from jarvis.desktop.shortcut import install_desktop_shortcut

    result = install_desktop_shortcut()
    print(result.get("message") or result)
    return 0 if result.get("ok") else 1


def cmd_update(args: argparse.Namespace) -> int:
    from jarvis.desktop.updater import apply_updates, check_updates

    cfgs = load_configs()
    desk = cfgs.get("desktop") or {}
    remote = str(desk.get("update_remote") or "origin")
    branch = str(desk.get("update_branch") or "main")
    extras = str(desk.get("update_extras") or "windows")
    if args.check_only:
        result = check_updates(remote=remote, branch=branch)
    else:
        result = apply_updates(
            remote=remote,
            branch=branch,
            extras=extras,
            confirm_dirty=bool(args.confirm_dirty),
        )
    print(result.get("message") or result)
    if result.get("needs_confirm"):
        print("Re-run with --confirm-dirty to proceed despite local changes (no hard reset).")
        return 2
    return 0 if result.get("ok") else 1


def cmd_check(args: argparse.Namespace) -> int:
    """Probe Ollama / LM Studio on this machine (run on Ferdinand's Windows PC)."""
    from jarvis.system_check import format_report, print_report_json, run_system_check

    report = run_system_check()
    if getattr(args, "json", False):
        print(print_report_json(report))
    else:
        print(format_report(report))
    return 0 if report.ok else 1


def cmd_memory(args: argparse.Namespace) -> int:
    """List, add, or forget lasting local memories (JSON under the Jarvis data dir)."""
    from jarvis.core.memory import build_memory_store, jarvis_data_dir, memory_store_path

    store = build_memory_store()
    action = args.memory_action
    if action == "path":
        print(memory_store_path())
        print(f"data_dir={jarvis_data_dir()}")
        return 0
    if action == "list":
        print(store.format_list())
        return 0
    if action == "add":
        result = store.remember(args.text)
        print(result.message)
        return 0 if result.ok else 1
    if action == "forget":
        result = store.forget(args.query)
        print(result.message)
        return 0 if result.ok else 1
    print(f"unknown memory action: {action}")
    return 2


def cmd_task(args: argparse.Namespace) -> int:
    """Print the persisted sandbox/goal task status."""
    from jarvis.core.task_progress import get_task_store

    snap = get_task_store().snapshot()
    if getattr(args, "json", False):
        import json

        print(json.dumps(snap.as_dict(), indent=2))
    else:
        print(snap.format_reply())
    return 0


def cmd_brain(args: argparse.Namespace) -> int:
    """Blueprint Phase 1–2 chat through BrainOrchestrator (local Qwen / web / Grok)."""
    from jarvis.core.orchestrator import BrainOrchestrator
    from jarvis.core.task_progress import attach_cli_progress_printer

    attach_cli_progress_printer()
    orch = BrainOrchestrator()
    turn = orch.chat(args.message, force_intent=args.intent)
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
    """Phase 2 live web search — SearXNG local or DuckDuckGo HTML fallback."""
    import json

    from jarvis.tools.web_search import WebSearchTool

    tool = WebSearchTool()
    result = tool.search(args.query, max_results=args.max_results)
    if getattr(args, "json", False):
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


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jarvis", description="JARVIS Phase 1–3 CLI")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("smoke", help="Run dry stub path (no GPU/API keys)")
    s.set_defaults(func=cmd_smoke)

    ck = sub.add_parser(
        "check",
        help="Probe local Ollama (:11434) and LM Studio (:1234/v1) — run on Windows host",
    )
    ck.add_argument("--json", action="store_true", help="Machine-readable output")
    ck.set_defaults(func=cmd_check)

    br = sub.add_parser(
        "brain",
        help="Brain: local Qwen2.5-7B; memory; web_search; sandbox desktop; Grok 4.7 for hard intents",
    )
    br.add_argument("message", help="User message")
    br.add_argument(
        "--intent",
        choices=["simple_chat", "complex_code", "deep_reasoning", "web_search", "desktop"],
        default=None,
        help="Force intent (otherwise heuristic from config/models.yaml)",
    )
    br.set_defaults(func=cmd_brain)

    tk = sub.add_parser(
        "task",
        help="Show the current (or last) sandbox/goal task: step, doing, recent actions",
    )
    tk.add_argument("--json", action="store_true", help="Machine-readable output")
    tk.set_defaults(func=cmd_task)

    mem = sub.add_parser(
        "memory",
        help="Lasting local memory: list / add / forget durable facts (not chat logs)",
    )
    mem_sub = mem.add_subparsers(dest="memory_action", required=True)
    mem_list = mem_sub.add_parser("list", help="Show stored memories")
    mem_list.set_defaults(func=cmd_memory)
    mem_add = mem_sub.add_parser("add", help="Store a durable fact")
    mem_add.add_argument("text", help="Preference, name, decision, or standing instruction")
    mem_add.set_defaults(func=cmd_memory)
    mem_forget = mem_sub.add_parser("forget", help="Drop a memory by id or matching words")
    mem_forget.add_argument("query", help="Memory id (m_…) or unique words from the fact")
    mem_forget.set_defaults(func=cmd_memory)
    mem_path = mem_sub.add_parser("path", help="Print the on-disk store path")
    mem_path.set_defaults(func=cmd_memory)

    se = sub.add_parser(
        "search",
        help="Phase 2 live web search (SearXNG optional; DuckDuckGo fallback; no LLM)",
    )
    se.add_argument("query", help="Search query")
    se.add_argument("--max-results", type=int, default=None)
    se.add_argument("--json", action="store_true", help="Machine-readable output")
    se.set_defaults(func=cmd_search)

    c = sub.add_parser("capture", help="Capture one frame via configured provider")
    c.set_defaults(func=cmd_capture)

    r = sub.add_parser("route", help="Capture + route through two-lane policy")
    r.add_argument("--workflow", default="describe")
    r.set_defaults(func=cmd_route)

    a = sub.add_parser("arm", help="Send a high-level skill to the sim arm")
    a.add_argument("skill", choices=[s.value for s in SkillName])
    a.add_argument("--x", type=float, default=None)
    a.add_argument("--y", type=float, default=None)
    a.add_argument("--z", type=float, default=None)
    a.set_defaults(func=cmd_arm)

    d = sub.add_parser(
        "desktop",
        help="Sandboxed desktop by default (auto-routes GUI). --host for gated Windows path",
    )
    d.add_argument(
        "phrase",
        nargs="?",
        default=None,
        help='Natural phrase, e.g. \'type "hello" in chrome\' or \'type hi in sandbox\'',
    )
    d.add_argument(
        "--action",
        choices=["focus_window", "type_text", "click", "search"],
        default="type_text",
        help="Used when phrase is omitted",
    )
    d.add_argument("--text", default=None, help="Text to type / search query")
    d.add_argument("--window", default=None, help="Window title substring (Chrome, Edge, …)")
    d.add_argument("--x", type=int, default=None, help="Click X (screen coords)")
    d.add_argument("--y", type=int, default=None, help="Click Y (screen coords)")
    d.add_argument(
        "--heuristic",
        choices=["address_bar", "search_box"],
        default=None,
        help="Click heuristic instead of x,y",
    )
    d.add_argument(
        "--confirm",
        action="store_true",
        help="Confirm live input when desktop.dry_run is false",
    )
    d.add_argument(
        "--sandbox",
        action="store_true",
        help="Force Phase 3 sandbox VM (never hijacks host mouse)",
    )
    d.add_argument(
        "--host",
        action="store_true",
        help="Legacy Windows host automation (dry-run + confirm; never default)",
    )
    d.set_defaults(func=cmd_desktop)

    sb = sub.add_parser(
        "sandbox",
        help="Phase 3 sandboxed virtual desktop (Docker + Xvfb + noVNC; no host hijack)",
    )
    sb_sub = sb.add_subparsers(dest="sandbox_action", required=True)

    sb_start = sb_sub.add_parser("start", help="docker compose up -d --build")
    sb_start.add_argument(
        "--no-build",
        action="store_true",
        help="Skip --build (use existing image)",
    )
    sb_start.set_defaults(func=cmd_sandbox)

    sb_stop = sb_sub.add_parser("stop", help="docker compose down")
    sb_stop.set_defaults(func=cmd_sandbox)

    sb_status = sb_sub.add_parser("status", help="Container + virtual display status")
    sb_status.add_argument("--json", action="store_true")
    sb_status.set_defaults(func=cmd_sandbox)

    sb_shot = sb_sub.add_parser("screenshot", help="Capture virtual display PNG")
    sb_shot.add_argument("--out", default=None, help="Host output path (default out/sandbox/)")
    sb_shot.add_argument("--json", action="store_true")
    sb_shot.set_defaults(func=cmd_sandbox)

    sb_click = sb_sub.add_parser("click", help="Click inside the VM (xdotool)")
    sb_click.add_argument("x", type=int)
    sb_click.add_argument("y", type=int)
    sb_click.add_argument("--json", action="store_true")
    sb_click.set_defaults(func=cmd_sandbox)

    sb_type = sb_sub.add_parser("type", help="Type into the focused VM window")
    sb_type.add_argument("text", help="Text to type inside the sandbox")
    sb_type.add_argument("--json", action="store_true")
    sb_type.set_defaults(func=cmd_sandbox)

    sb_open = sb_sub.add_parser("open", help="Open URL in Chromium inside the VM")
    sb_open.add_argument("url", help="http(s) or about: URL")
    sb_open.add_argument("--json", action="store_true")
    sb_open.set_defaults(func=cmd_sandbox)

    u = sub.add_parser("ui", help="Always-on-top JARVIS HUD (needs pip install -e '.[desktop]')")
    u.set_defaults(func=cmd_ui)

    sp = sub.add_parser("speak", help="Speak text via configured TTS (edge-tts / SAPI)")
    sp.add_argument("text", help="Text to speak")
    sp.set_defaults(func=cmd_speak)

    sc = sub.add_parser(
        "install-shortcut",
        help="Create a Desktop JARVIS shortcut (Windows; uses scripts/windows)",
    )
    sc.set_defaults(func=cmd_install_shortcut)

    up = sub.add_parser(
        "update",
        help="Fetch/pull origin/main and reinstall .[windows] (same as HUD ↻)",
    )
    up.add_argument(
        "--check-only",
        action="store_true",
        help="Only fetch and report behind/dirty; do not pull",
    )
    up.add_argument(
        "--confirm-dirty",
        action="store_true",
        help="Allow pull when the working tree has local changes (never hard-resets)",
    )
    up.set_defaults(func=cmd_update)

    return p


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main(sys.argv[1:])
