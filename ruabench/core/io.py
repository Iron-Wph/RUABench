"""Atomic UTF-8 text and JSON file writers."""

from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any


def write_text_atomic(path: str | os.PathLike[str], text: str) -> Path:
    """Write UTF-8 text atomically via a same-directory temporary file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=target.parent,
        prefix=f".{target.name}.",
        suffix=".tmp",
        delete=False,
    )
    try:
        with temporary as stream:
            stream.write(text)
        os.replace(temporary.name, target)
    finally:
        Path(temporary.name).unlink(missing_ok=True)
    return target


def write_json_atomic(path: str | os.PathLike[str], record: Any) -> Path:
    """Serialize ``record`` as strict UTF-8 JSON and write it atomically."""
    payload = json.dumps(record, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    return write_text_atomic(path, payload)


__all__ = ["write_json_atomic", "write_text_atomic"]
