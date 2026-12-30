"""Aerial imagery provider: legally cacheable EOX Sentinel-2 (CC BY 4.0)
plus dynamic client-side basemap descriptors (Esri World Imagery never bundled).
"""

from __future__ import annotations

import io
import math
from pathlib import Path

import requests
from PIL import Image

from ..cache import USER_AGENT, cache_key, read_bytes_cache, write_bytes_cache
from ..geo import latlon_to_tile, tile_to_latlon_bounds
from ..models import BBox, SourceAttribution

EOX_S2_WMTS = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2024_3857/default/g/{z}/{y}/{x}.jpg"


def fetch_eox_aerial(
    bbox: BBox, output_path: Path, cache_dir: Path, zoom: int = 15
) -> SourceAttribution:
    """Stitch and crop EOX Sentinel-2 Cloudless 2024 (CC BY 4.0) for `bbox`."""
    x0, y0 = latlon_to_tile(bbox.north, bbox.west, zoom)
    x1, y1 = latlon_to_tile(bbox.south, bbox.east, zoom)
    tx_min, tx_max = min(x0, x1), max(x0, x1)
    ty_min, ty_max = min(y0, y1), max(y0, y1)
    if (tx_max - tx_min + 1) * (ty_max - ty_min + 1) > 16:
        zoom = max(12, zoom - 1)
        x0, y0 = latlon_to_tile(bbox.north, bbox.west, zoom)
        x1, y1 = latlon_to_tile(bbox.south, bbox.east, zoom)
        tx_min, tx_max = min(x0, x1), max(x0, x1)
        ty_min, ty_max = min(y0, y1), max(y0, y1)

    tiles_w = (tx_max - tx_min + 1) * 256
    tiles_h = (ty_max - ty_min + 1) * 256
    canvas = Image.new("RGB", (tiles_w, tiles_h))
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    try:
        for ty in range(ty_min, ty_max + 1):
            for tx in range(tx_min, tx_max + 1):
                key = cache_key("eox_s2", str(zoom), str(tx), str(ty))
                raw = read_bytes_cache(cache_dir, "aerial", key, ".jpg")
                if raw is None:
                    url = EOX_S2_WMTS.format(z=zoom, y=ty, x=tx)
                    resp = session.get(url, timeout=20)
                    resp.raise_for_status()
                    raw = resp.content
                    write_bytes_cache(cache_dir, "aerial", key, raw, ".jpg")
                tile_img = Image.open(io.BytesIO(raw)).convert("RGB")
                canvas.paste(tile_img, ((tx - tx_min) * 256, (ty - ty_min) * 256))

        tw, _, _, tn = tile_to_latlon_bounds(tx_min, ty_min, zoom)
        _, ts, te, _ = tile_to_latlon_bounds(tx_max, ty_max, zoom)

        def _merc_y(lat_deg: float) -> float:
            r = math.radians(max(-85.05112878, min(85.05112878, lat_deg)))
            return math.log(math.tan(math.pi / 4.0 + r / 2.0))

        my_n, my_s = _merc_y(tn), _merc_y(ts)
        left = int((bbox.west - tw) / max(1e-9, te - tw) * tiles_w)
        right = int((bbox.east - tw) / max(1e-9, te - tw) * tiles_w)
        top = int((my_n - _merc_y(bbox.north)) / max(1e-9, my_n - my_s) * tiles_h)
        bottom = int((my_n - _merc_y(bbox.south)) / max(1e-9, my_n - my_s) * tiles_h)
        cropped = canvas.crop(
            (
                max(0, left),
                max(0, top),
                min(tiles_w, max(left + 1, right)),
                min(tiles_h, max(top + 1, bottom)),
            )
        )
        # Upscale smoothly to 1024px wide for clean UV sampling alongside procedural details
        cropped = cropped.resize(
            (1024, max(256, int(1024 * cropped.height / max(1, cropped.width)))),
            Image.Resampling.BICUBIC,
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        cropped.save(output_path, format="JPEG", quality=88)
        return SourceAttribution(
            id="eox_s2cloudless_2024",
            name="EOX Sentinel-2 Cloudless 2024",
            role="aerial_imagery",
            license="CC BY 4.0",
            attribution="Contains modified Copernicus Sentinel data 2024, © EOX IT Services GmbH",
            url="https://s2maps.eu/",
            status="used",
            feature_count=1,
            resolution="10 m global mosaic (cropped & cacheable)",
            notes=(
                "Legally redistributable base imagery; client also supports optional "
                "live high-res Esri tiles with attribution."
            ),
        )
    except Exception as exc:
        return SourceAttribution(
            id="eox_s2cloudless_2024",
            name="EOX Sentinel-2 Cloudless 2024",
            role="aerial_imagery",
            license="CC BY 4.0",
            attribution="© EOX IT Services GmbH",
            url="https://s2maps.eu/",
            status="error",
            notes=f"Unavailable ({type(exc).__name__})",
        )
