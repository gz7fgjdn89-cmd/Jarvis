"""Sandbox VM screen/mouse controller stub — Phase 3."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VmActionResult:
    ok: bool
    message: str


class VmController:
    """Connects to Docker/VM virtual display. Host desktop must stay untouched."""

    name = "vm_controller"

    def screenshot(self) -> VmActionResult:
        return VmActionResult(
            ok=False,
            message="vm_controller.screenshot is a Phase 3 stub (sandbox_vm + Xvfb).",
        )

    def click(self, x: int, y: int) -> VmActionResult:
        return VmActionResult(
            ok=False,
            message=f"vm_controller.click({x}, {y}) is a Phase 3 stub — never hijacks host desktop.",
        )

    def type_text(self, text: str) -> VmActionResult:
        return VmActionResult(
            ok=False,
            message=f"vm_controller.type_text({text!r}) is a Phase 3 stub.",
        )
