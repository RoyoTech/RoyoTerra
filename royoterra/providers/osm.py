"""OpenStreetMap Overpass API provider with mirror failover and local caching."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import requests

from ..cache import USER_AGENT, cache_key, read_json_cache, write_json_cache
from ..models import BBox, SourceAttribution

OVERPASS_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
]


def _build_query(bbox: BBox) -> str:
    s, w, n, e = bbox.south, bbox.west, bbox.north, bbox.east
    return f"""
[out:json][timeout:45];
(
  node({s},{w},{n},{e});
  way({s},{w},{n},{e});
  relation["building"]({s},{w},{n},{e});
  relation["leisure"]({s},{w},{n},{e});
  relation["landuse"]({s},{w},{n},{e});
);
out tags geom;
""".strip()


def fetch_osm(
    bbox: BBox, cache_dir: Path, use_cache: bool = True
) -> tuple[list[dict[str, Any]], SourceAttribution]:
    """Download all relevant OSM elements inside `bbox` with geometry attached."""
    key = cache_key(
        "osm_v1",
        f"{bbox.south:.6f}",
        f"{bbox.west:.6f}",
        f"{bbox.north:.6f}",
        f"{bbox.east:.6f}",
    )
    if use_cache:
        cached = read_json_cache(cache_dir, "osm", key)
        if cached is not None and isinstance(cached, dict):
            elements = cached.get("elements", [])
            return elements, SourceAttribution(
                id="openstreetmap",
                name="OpenStreetMap (Overpass API)",
                role="vectors_semantics",
                license="ODbL 1.0",
                attribution="© OpenStreetMap contributors",
                url="https://www.openstreetmap.org/copyright",
                status="used",
                feature_count=len(elements),
                resolution="Community-surveyed vector geometry",
                notes="Loaded from local cache",
            )

    query = _build_query(bbox)
    last_err: Exception | None = None
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    for attempt, endpoint in enumerate(OVERPASS_MIRRORS):
        try:
            resp = session.post(endpoint, data={"data": query}, timeout=55)
            if resp.status_code == 429 or resp.status_code >= 500:
                last_err = RuntimeError(f"HTTP {resp.status_code} from {endpoint}")
                time.sleep(1.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            payload = resp.json()
            elements = payload.get("elements", [])
            write_json_cache(cache_dir, "osm", key, {"elements": elements})
            return elements, SourceAttribution(
                id="openstreetmap",
                name="OpenStreetMap (Overpass API)",
                role="vectors_semantics",
                license="ODbL 1.0",
                attribution="© OpenStreetMap contributors",
                url="https://www.openstreetmap.org/copyright",
                status="used" if elements else "empty",
                feature_count=len(elements),
                resolution="Community-surveyed vector geometry",
                notes=f"Fetched via {endpoint}",
            )
        except Exception as exc:
            last_err = exc
            time.sleep(1.0)

    raise RuntimeError(f"All Overpass mirrors failed: {last_err}")
