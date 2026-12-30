"""Microsoft Global ML Building Footprints manifest resolver (optional provider).

Uses the public dataset-links.csv manifest (2026-07-24 release or legacy fallback)
and Bing Maps Level-9 quadkeys to identify the exact country/quadkey GeoJSONL file.
Pattern aligned with VoxCity (MIT) mbfp downloader.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

import requests

from ..cache import USER_AGENT
from ..geo import quadkeys_for_bbox
from ..models import BBox

MS_MANIFEST_URLS = [
    "https://bfppub.blob.core.windows.net/$web/2026-07-24/dataset-links.csv",
    "https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv",
]


@dataclass(frozen=True)
class QuadkeyAsset:
    location: str
    quadkey: str
    url: str
    size: str
    upload_date: str


def find_mbfp_assets(bbox: BBox, timeout: int = 30) -> list[QuadkeyAsset]:
    """Return direct download URLs for Microsoft ML Building Footprints touching `bbox`."""
    qks = set(quadkeys_for_bbox(bbox, zoom=9))
    last_err: Exception | None = None
    for manifest_url in MS_MANIFEST_URLS:
        try:
            resp = requests.get(manifest_url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            resp.raise_for_status()
            reader = csv.DictReader(io.StringIO(resp.text))
            assets = [
                QuadkeyAsset(
                    location=row.get("Location", ""),
                    quadkey=row.get("QuadKey", ""),
                    url=row.get("Url", ""),
                    size=row.get("Size", ""),
                    upload_date=row.get("UploadDate", ""),
                )
                for row in reader
                if row.get("QuadKey") in qks
            ]
            return assets
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"Could not fetch Microsoft Building Footprints manifest: {last_err}")
