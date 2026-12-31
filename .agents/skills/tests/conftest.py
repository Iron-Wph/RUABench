"""Shared module loader for offline RUABench agent-skill unit tests."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILLS_DIR = REPO_ROOT / ".agents" / "skills"


def load_skill_module(name: str, rel_path: str) -> ModuleType:
    """Load a skill script relative to ``.agents/skills/`` without touching cwd."""
    skills_str = str(SKILLS_DIR)
    added = False
    if skills_str not in sys.path:
        sys.path.insert(0, skills_str)
        added = True
    try:
        path = SKILLS_DIR / rel_path
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        if added and skills_str in sys.path:
            sys.path.remove(skills_str)
