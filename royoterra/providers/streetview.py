"""Pluggable street-level imagery availability probes (Panoramax, KartaView, Mapillary).

Reports honest coverage, API status, and license metadata without fabricating photos.
"""

from __future__ import annotations

import os
from typing import Any

import requests

from ..cache import USER_AGENT
from ..models import BBox, SourceAttribution


def probe_streetview(
    bbox: BBox, providers: list[str]
) -> tuple[dict[str, Any], list[SourceAttribution]]:
    """Query enabled open street-level imagery APIs for coverage inside `bbox`."""
    results: dict[str, Any] = {"providers": {}, "total_images": 0, "samples": []}
    attributions: list[SourceAttribution] = []
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    clat, clon = bbox.center

    if "panoramax" in providers:
        try:
            url = (
                f"https://api.panoramax.xyz/api/search"
                f"?bbox={bbox.west},{bbox.south},{bbox.east},{bbox.north}&limit=10"
            )
            resp = session.get(url, timeout=12)
            resp.raise_for_status()
            feats = resp.json().get("features", [])
            results["providers"]["panoramax"] = {"status": "ok", "count": len(feats)}
            results["total_images"] += len(feats)
            for f in feats[:5]:
                coords = (f.get("geometry") or {}).get("coordinates") or []
                if len(coords) >= 2:
                    results["samples"].append(
                        {
                            "provider": "panoramax",
                            "lon": coords[0],
                            "lat": coords[1],
                            "url": (f.get("assets") or {}).get("thumb", {}).get("href"),
                        }
                    )
            attributions.append(
                SourceAttribution(
                    id="panoramax",
                    name="Panoramax (Open STAC API)",
                    role="street_level_imagery",
                    license="CC BY-SA 4.0 / Etalab 2.0",
                    attribution="© Panoramax & contributors",
                    url="https://panoramax.xyz/",
                    status="used" if feats else "empty",
                    feature_count=len(feats),
                    notes="Token-free federated street imagery probe",
                )
            )
        except Exception as exc:
            results["providers"]["panoramax"] = {"status": "error", "error": str(exc)[:100]}
            attributions.append(
                SourceAttribution(
                    id="panoramax",
                    name="Panoramax (Open STAC API)",
                    role="street_level_imagery",
                    license="CC BY-SA 4.0 / Etalab 2.0",
                    attribution="© Panoramax & contributors",
                    url="https://panoramax.xyz/",
                    status="error",
                    notes=str(exc)[:100],
                )
            )

    if "kartaview" in providers:
        try:
            url = (
                f"https://api.kartaview.org/2.0/photo/"
                f"?lat={clat:.6f}&lng={clon:.6f}&radius=280&itemsPerPage=10"
            )
            resp = session.get(url, timeout=12)
            resp.raise_for_status()
            data = (resp.json().get("result") or {}).get("data") or []
            results["providers"]["kartaview"] = {"status": "ok", "count": len(data)}
            results["total_images"] += len(data)
            attributions.append(
                SourceAttribution(
                    id="kartaview",
                    name="KartaView",
                    role="street_level_imagery",
                    license="CC BY-SA 4.0",
                    attribution="© Grab & KartaView contributors",
                    url="https://kartaview.org/",
                    status="used" if data else "empty",
                    feature_count=len(data),
                    notes="Token-free open street imagery probe",
                )
            )
        except Exception as exc:
            results["providers"]["kartaview"] = {"status": "error", "error": str(exc)[:100]}
            attributions.append(
                SourceAttribution(
                    id="kartaview",
                    name="KartaView",
                    role="street_level_imagery",
                    license="CC BY-SA 4.0",
                    attribution="© Grab & KartaView contributors",
                    url="https://kartaview.org/",
                    status="error",
                    notes=str(exc)[:100],
                )
            )

    if "mapillary" in providers:
        token = os.environ.get("MAPILLARY_TOKEN", "").strip()
        if not token:
            results["providers"]["mapillary"] = {"status": "skipped_no_token", "count": 0}
            attributions.append(
                SourceAttribution(
                    id="mapillary",
                    name="Mapillary API v4",
                    role="street_level_imagery",
                    license="CC BY-SA 4.0",
                    attribution="© Mapillary / Meta contributors",
                    url="https://www.mapillary.com/developer",
                    status="skipped",
                    notes=(
                        "Set MAPILLARY_TOKEN env var to query Mapillary imagery "
                        "(free developer key)."
                    ),
                )
            )
        else:
            try:
                url = (
                    "https://graph.mapillary.com/images"
                    f"?access_token={token}&fields=id,geometry,thumb_256_url"
                    f"&bbox={bbox.west},{bbox.south},{bbox.east},{bbox.north}&limit=10"
                )
                resp = session.get(url, timeout=15)
                resp.raise_for_status()
                items = resp.json().get("data") or []
                results["providers"]["mapillary"] = {"status": "ok", "count": len(items)}
                results["total_images"] += len(items)
                attributions.append(
                    SourceAttribution(
                        id="mapillary",
                        name="Mapillary API v4",
                        role="street_level_imagery",
                        license="CC BY-SA 4.0",
                        attribution="© Mapillary / Meta contributors",
                        url="https://www.mapillary.com/",
                        status="used" if items else "empty",
                        feature_count=len(items),
                    )
                )
            except Exception as exc:
                results["providers"]["mapillary"] = {"status": "error", "error": str(exc)[:100]}

    return results, attributions
