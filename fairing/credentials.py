"""Resolve one provider's credential at client construction."""
import os
from functools import lru_cache
from pathlib import Path


def credential(name: str) -> str:
    direct = os.environ.get(name, "").strip()
    filename = os.environ.get(name + "_FILE")
    if filename is None:
        return direct
    if direct or not filename or not Path(filename).is_absolute():
        raise ValueError(f"{name} requires exactly one credential source")
    return _read(filename, name)


@lru_cache(maxsize=3)
def _read(filename, name):
    try:
        value = Path(filename).read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        raise ValueError(f"{name} credential file unavailable") from None
    if not value or "\n" in value or "\0" in value:
        raise ValueError(f"{name} credential file invalid")
    return value
