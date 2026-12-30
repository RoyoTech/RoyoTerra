"""Lightweight disk cache for reproducible, polite open-data fetching."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

USER_AGENT = "RoyoTerra/0.1 (https://github.com/RoyoTech/RoyoTerra; open digital twin engine)"


def default_cache_dir() -> Path:
    path = Path.home() / ".cache" / "royoterra"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_key(*parts: str) -> str:
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]
    return digest


def read_json_cache(cache_dir: Path, namespace: str, key: str) -> Any | None:
    path = cache_dir / namespace / f"{key}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def write_json_cache(cache_dir: Path, namespace: str, key: str, data: Any) -> Path:
    target = cache_dir / namespace
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"{key}.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def read_bytes_cache(cache_dir: Path, namespace: str, key: str, ext: str = ".bin") -> bytes | None:
    path = cache_dir / namespace / f"{key}{ext}"
    if not path.exists():
        return None
    try:
        return path.read_bytes()
    except Exception:
        return None


def write_bytes_cache(
    cache_dir: Path, namespace: str, key: str, payload: bytes, ext: str = ".bin"
) -> Path:
    target = cache_dir / namespace
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"{key}{ext}"
    path.write_bytes(payload)
    return path
