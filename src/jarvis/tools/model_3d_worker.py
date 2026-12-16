"""3D specialist stub — TripoSR / Blender headless land in Phase 4."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Model3DResult:
    ok: bool
    message: str
    output_path: Path | None = None


class Model3DWorker:
    """VRAM-relay 3D job. Requires vram_manager unload/reload in Phase 4."""

    name = "model_3d_worker"

    def generate(self, prompt: str, *, output_dir: Path | None = None) -> Model3DResult:
        dest = output_dir or Path("out") / "meshes"
        return Model3DResult(
            ok=False,
            message=(
                "model_3d_worker is a Phase 4 stub. "
                f"Would generate mesh for {prompt!r} into {dest}."
            ),
            output_path=None,
        )
