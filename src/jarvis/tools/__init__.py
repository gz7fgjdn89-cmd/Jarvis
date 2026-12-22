"""Specialist / MCP tools (Phase 2 web search + Phase 3 sandbox VM; Phase 4 stubs)."""

from jarvis.tools.desktop_agent import DesktopAgent
from jarvis.tools.model_3d_worker import Model3DWorker
from jarvis.tools.vm_controller import VmController
from jarvis.tools.web_search import WebSearchTool

__all__ = ["WebSearchTool", "VmController", "DesktopAgent", "Model3DWorker"]
