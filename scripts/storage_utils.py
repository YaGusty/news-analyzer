"""
Atomic filesystem persistence helpers for News Analyzer.
Ensures JSON state files and PID files are never truncated on abrupt process termination.
"""

import json
import os
import tempfile
from pathlib import Path


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text to `path` via temp file + fsync + os.replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(target.parent),
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, target)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def atomic_write_json(path: Path, data, indent: int = 2) -> None:
    """Atomically serialize JSON (`ensure_ascii=False`) to `path`."""
    serialized = json.dumps(data, ensure_ascii=False, indent=indent)
    atomic_write_text(path, serialized)
