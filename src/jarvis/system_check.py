"""Probe local Ollama / LM Studio endpoints (no GPU probing from cloud VMs)."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from jarvis.core.orchestrator import load_models_config
from jarvis.routing.vision_http import http_get_json
from jarvis.win_subprocess import hidden_subprocess_kwargs


@dataclass
class EndpointReport:
    name: str
    url: str
    reachable: bool
    detail: str
    models: list[str] = field(default_factory=list)
    has_qwen25_7b: bool = False
    version: str | None = None


@dataclass
class SystemCheckReport:
    host_os: str
    note: str
    ollama: EndpointReport
    lmstudio: EndpointReport
    vulkan_notes: list[str]
    ok: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _model_looks_like_qwen25_7b(name: str) -> bool:
    n = name.lower().replace("-", "").replace("_", "")
    has_qwen = "qwen2.5" in name.lower() or "qwen25" in n
    has_7b = "7b" in n
    return has_qwen and has_7b


def _check_ollama(host: str, timeout: float = 5.0) -> EndpointReport:
    host = host.rstrip("/")
    try:
        version_data = http_get_json(f"{host}/api/version", timeout=timeout)
        version = str(version_data.get("version") or version_data)
    except Exception as exc:
        return EndpointReport(
            name="ollama",
            url=host,
            reachable=False,
            detail=f"unreachable: {exc}",
        )
    models: list[str] = []
    try:
        tags = http_get_json(f"{host}/api/tags", timeout=timeout)
        for item in tags.get("models") or []:
            if isinstance(item, dict):
                name = str(item.get("name") or item.get("model") or "").strip()
                if name:
                    models.append(name)
    except Exception as exc:
        return EndpointReport(
            name="ollama",
            url=host,
            reachable=True,
            detail=f"version ok but tags failed: {exc}",
            version=version,
        )
    has = any(_model_looks_like_qwen25_7b(m) for m in models)
    return EndpointReport(
        name="ollama",
        url=host,
        reachable=True,
        detail="ok" if has else "reachable — pull qwen2.5:7b (Q4_K_M) for Phase 1 dispatcher",
        models=models,
        has_qwen25_7b=has,
        version=version,
    )


def _check_lmstudio(host: str, timeout: float = 5.0) -> EndpointReport:
    host = host.rstrip("/")
    models_url = f"{host}/models"
    try:
        data = http_get_json(models_url, timeout=timeout)
    except Exception as exc:
        return EndpointReport(
            name="lmstudio",
            url=host,
            reachable=False,
            detail=f"unreachable: {exc}",
        )
    models: list[str] = []
    for item in data.get("data") or []:
        if isinstance(item, dict):
            mid = str(item.get("id") or "").strip()
            if mid:
                models.append(mid)
    has = any(_model_looks_like_qwen25_7b(m) for m in models)
    return EndpointReport(
        name="lmstudio",
        url=host,
        reachable=True,
        detail="ok" if has else "reachable — load Qwen2.5-7B Instruct Q4_K_M in LM Studio",
        models=models,
        has_qwen25_7b=has,
    )


def _vulkan_notes() -> list[str]:
    """Best-effort local notes — never invent GPU presence from a remote cloud VM."""
    notes: list[str] = [
        "Target GPU (Ferdinand's PC): AMD Radeon RX 5700 (~8 GB VRAM), gfx1010 / RDNA1.",
        "Use Ollama Vulkan or LM Studio Vulkan backend — not CUDA/NIM.",
        "Dispatcher model budget: Qwen2.5-7B Q4_K_M (~4.8 GB VRAM).",
    ]
    system = platform.system().lower()
    if system != "windows":
        notes.append(
            f"This process is running on {platform.system()} — "
            "it cannot see the Windows RX 5700. Run "
            "scripts/windows/check-local-inference.ps1 on that PC."
        )
        return notes

    # Windows-only: try mild probes without claiming VRAM measurements.
    where_vulkan = shutil.which("vulkaninfo")
    if where_vulkan:
        try:
            proc = subprocess.run(
                [where_vulkan, "--summary"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                **hidden_subprocess_kwargs(),
            )
            out = (proc.stdout or "") + (proc.stderr or "")
            if "AMD" in out or "Radeon" in out or "5700" in out:
                notes.append("vulkaninfo --summary mentions AMD/Radeon (good sign for Vulkan).")
            elif proc.returncode == 0:
                notes.append("vulkaninfo ran; confirm an AMD device appears in the summary.")
            else:
                notes.append("vulkaninfo present but summary failed — check GPU drivers.")
        except Exception as exc:
            notes.append(f"vulkaninfo probe failed: {exc}")
    else:
        notes.append(
            "vulkaninfo not on PATH. Install Vulkan SDK or GPU drivers, "
            "and enable Vulkan in Ollama/LM Studio."
        )
    return notes


def run_system_check(config_dir: Path | None = None) -> SystemCheckReport:
    cfg = load_models_config(config_dir)
    dispatcher = cfg.get("dispatcher") or {}
    ollama_host = str((dispatcher.get("ollama") or {}).get("host") or "http://127.0.0.1:11434")
    lm_host = str((dispatcher.get("lmstudio") or {}).get("host") or "http://127.0.0.1:1234/v1")
    ollama = _check_ollama(ollama_host)
    lmstudio = _check_lmstudio(lm_host)
    notes = _vulkan_notes()
    ok = ollama.reachable or lmstudio.reachable
    note = (
        "At least one local engine is reachable."
        if ok
        else "Neither Ollama nor LM Studio responded on localhost."
    )
    return SystemCheckReport(
        host_os=f"{platform.system()} {platform.release()}",
        note=note,
        ollama=ollama,
        lmstudio=lmstudio,
        vulkan_notes=notes,
        ok=ok,
    )


def format_report(report: SystemCheckReport) -> str:
    lines = [
        f"host: {report.host_os}",
        f"status: {'OK' if report.ok else 'FAIL'} — {report.note}",
        "",
        f"Ollama ({report.ollama.url})",
        f"  reachable: {report.ollama.reachable}",
        f"  version: {report.ollama.version or 'n/a'}",
        f"  qwen2.5:7b-like: {report.ollama.has_qwen25_7b}",
        f"  models: {', '.join(report.ollama.models) or '(none)'}",
        f"  detail: {report.ollama.detail}",
        "",
        f"LM Studio ({report.lmstudio.url})",
        f"  reachable: {report.lmstudio.reachable}",
        f"  qwen2.5:7b-like: {report.lmstudio.has_qwen25_7b}",
        f"  models: {', '.join(report.lmstudio.models) or '(none)'}",
        f"  detail: {report.lmstudio.detail}",
        "",
        "Vulkan / AMD notes:",
    ]
    for note in report.vulkan_notes:
        lines.append(f"  - {note}")
    return "\n".join(lines)


def print_report_json(report: SystemCheckReport) -> str:
    return json.dumps(report.to_dict(), indent=2)
