"""Isolate lasting memory from the developer/CI home directory."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_jarvis_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path / "jarvis-data"))
    from jarvis.core.task_progress import reset_task_store_for_tests

    reset_task_store_for_tests()
    yield
    reset_task_store_for_tests()
