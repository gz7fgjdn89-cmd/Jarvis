from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"expected mapping in {path}")
    return data


def load_configs(config_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    root = config_dir or (repo_root() / "configs")
    return {
        "routing": load_yaml(root / "routing.yaml"),
        "capture": load_yaml(root / "capture.yaml"),
        "safety": load_yaml(root / "safety.yaml"),
        "speech": load_yaml(root / "speech.yaml"),
        "desktop": load_yaml(root / "desktop.yaml"),
    }
