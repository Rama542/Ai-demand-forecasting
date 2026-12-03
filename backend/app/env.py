"""Load local ``.env`` files into the process environment.

Hosts such as Render inject real environment variables, and those always win:
a value already present in ``os.environ`` is never overwritten. Locally this
reads ``backend/.env`` and then the repository-root ``.env`` (the file the
Next.js app also uses), so one file configures both halves of the app.
"""
from __future__ import annotations

import os
from pathlib import Path

_BACKEND = Path(__file__).resolve().parent.parent
_CANDIDATES = (_BACKEND / ".env", _BACKEND.parent / ".env")


def _parse(line: str) -> tuple[str, str] | None:
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        return None
    if line.startswith("export "):
        line = line[len("export "):]
    key, _, value = line.partition("=")
    key = key.strip()
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    elif " #" in value:  # inline comment after an unquoted value
        value = value.split(" #", 1)[0].rstrip()
    return (key, value) if key else None


def load_env() -> list[str]:
    """Set unset variables from the first .env files found; return their paths."""
    loaded = []
    for path in _CANDIDATES:
        if not path.is_file():
            continue
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            pair = _parse(raw)
            if pair and pair[0] not in os.environ:
                os.environ[pair[0]] = pair[1]
        loaded.append(str(path))
    return loaded


load_env()
