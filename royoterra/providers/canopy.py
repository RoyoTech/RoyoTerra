"""Meta / WRI High Resolution Canopy Height Maps V2 provider (AWS Open Data COG).

License: CC BY 4.0 (Meta & World Resources Institute).
Anonymous HTTPS access; tile naming pattern aligned with VoxCity (MIT).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds
from scipy.ndimage import gaussian_filter, maximum_filter

from ..cache import cache_key, read_json_cache, write_json_cache
from ..geo import LocalProjector, quadkeys_for_bbox
from ..models import BBox, SourceAttribution

CHMV2_BASE_URL = (
    "https://dataforgood-fb-data.s3.amazonaws.com/forests/v2/global/dinov3_global_chm_v2_ml3"
)
CHMV2_ZOOM = 10


def fetch_chmv2_canopy(
    bbox: BBox,
    projector: LocalProjector,
    cache_dir: Path,
    use_cache: bool = True,
) -> tuple[dict[str, Any] | None, SourceAttribution]:
    """Fetch a clipped ~1.2m canopy height raster and extract tree peaks inside `bbox`."""
    key = cache_key(
        "chmv2_v1",
        f"{bbox.south:.6f}",
        f"{bbox.west:.6f}",
        f"{bbox.north:.6f}",
        f"{bbox.east:.6f}",
    )
    if use_cache:
        cached = read_json_cache(cache_dir, "canopy", key)
        if isinstance(cached, dict) and "peaks" in cached:
            return cached, SourceAttribution(
                id="meta_wri_chmv2",
                name="Meta / WRI Canopy Height Maps V2 (DINOv3)",
                role="vegetation",
                license="CC BY 4.0",
                attribution="© Meta & World Resources Institute (WRI)",
                url="https://registry.opendata.aws/dataforgood-fb-forestsv2/",
                status="used" if cached["peaks"] else "empty",
                feature_count=len(cached["peaks"]),
                resolution="~1.2 m/px (EPSG:3857 zoom-10 COG)",
                notes="Loaded from local cache",
            )

    qks = quadkeys_for_bbox(bbox, CHMV2_ZOOM)
    if len(qks) > 4:
        return None, SourceAttribution(
            id="meta_wri_chmv2",
            name="Meta / WRI Canopy Height Maps V2 (DINOv3)",
            role="vegetation",
            license="CC BY 4.0",
            attribution="© Meta & World Resources Institute (WRI)",
            url="https://registry.opendata.aws/dataforgood-fb-forestsv2/",
            status="skipped",
            notes="Area spans >4 zoom-10 tiles",
        )

    env = rasterio.Env(
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
        GDAL_HTTP_TIMEOUT="25",
        GDAL_HTTP_MAX_RETRY="2",
    )
    try:
        chm_arr: np.ndarray | None = None
        chm_crs = None
        chm_transform = None
        with env:
            for qk in qks:
                url = f"/vsicurl/{CHMV2_BASE_URL}/chm/{qk}.tif"
                try:
                    with rasterio.open(url) as src:
                        wb, sb, eb, nb = transform_bounds(
                            "EPSG:4326", src.crs, bbox.west, bbox.south, bbox.east, bbox.north
                        )
                        win = from_bounds(wb, sb, eb, nb, transform=src.transform)
                        win = win.intersection(rasterio.windows.Window(0, 0, src.width, src.height))
                        if win.width < 2 or win.height < 2:
                            continue
                        arr = src.read(1, window=win).astype(np.float32)
                        # Sentinel 255 = no canopy / nodata
                        arr[(arr >= 250) | (arr < 0)] = 0.0
                        chm_arr = arr
                        chm_crs = src.crs
                        chm_transform = src.window_transform(win)
                        break
                except Exception:
                    continue

        if chm_arr is None or chm_transform is None or chm_crs is None:
            return None, SourceAttribution(
                id="meta_wri_chmv2",
                name="Meta / WRI Canopy Height Maps V2 (DINOv3)",
                role="vegetation",
                license="CC BY 4.0",
                attribution="© Meta & World Resources Institute (WRI)",
                url="https://registry.opendata.aws/dataforgood-fb-forestsv2/",
                status="empty",
                feature_count=0,
                resolution="~1.2 m/px",
                notes="No matching CHMv2 tile available for bbox",
            )

        # Detect local canopy peaks (real tree crown tops >= 2.5m)
        from rasterio.warp import transform as warp_xy

        smoothed = gaussian_filter(chm_arr, sigma=1.1)
        local_max = maximum_filter(smoothed, size=5)
        peak_mask = (smoothed == local_max) & (smoothed >= 2.5)
        ys, xs = np.where(peak_mask)

        # Sample local metric coordinates for every detected peak
        xs_m, ys_m = rasterio.transform.xy(chm_transform, ys, xs)
        lons, lats = warp_xy(chm_crs, "EPSG:4326", xs_m, ys_m)

        peaks: list[dict[str, float]] = []
        for r_i, c_i, lon, lat in zip(ys.tolist(), xs.tolist(), lons, lats, strict=False):
            h_raw = float(chm_arr[r_i, c_i])
            if h_raw < 2.2 or h_raw > 45.0:
                continue
            east_m, north_m = projector.to_local(float(lon), float(lat))
            peaks.append(
                {
                    "east": round(east_m, 2),
                    "north": round(north_m, 2),
                    "lon": round(float(lon), 6),
                    "lat": round(float(lat), 6),
                    "height_m": round(h_raw, 2),
                }
            )

        # Downsample full CHM grid for fast lookup when matching OSM trees
        step = max(1, int(max(chm_arr.shape) / 160))
        small = chm_arr[::step, ::step]
        sh, sw = small.shape
        x_w, y_n = chm_transform * (0, 0)
        x_e, y_s = chm_transform * (chm_arr.shape[1], chm_arr.shape[0])
        bounds_lon, bounds_lat = warp_xy(chm_crs, "EPSG:4326", [x_w, x_e], [y_n, y_s])
        payload = {
            "width": sw,
            "height": sh,
            "west": float(min(bounds_lon)),
            "east": float(max(bounds_lon)),
            "south": float(min(bounds_lat)),
            "north": float(max(bounds_lat)),
            "max_height_m": round(float(np.max(chm_arr)), 2),
            "mean_canopy_m": round(
                float(np.mean(chm_arr[chm_arr >= 2.0])) if np.any(chm_arr >= 2.0) else 0.0, 2
            ),
            "canopy_cover_pct": round(float(np.mean(chm_arr >= 2.0) * 100.0), 1),
            "peaks": peaks,
            "grid": [[round(float(v), 1) for v in row] for row in small],
        }
        write_json_cache(cache_dir, "canopy", key, payload)
        return payload, SourceAttribution(
            id="meta_wri_chmv2",
            name="Meta / WRI Canopy Height Maps V2 (DINOv3)",
            role="vegetation",
            license="CC BY 4.0",
            attribution="© Meta & World Resources Institute (WRI)",
            url="https://registry.opendata.aws/dataforgood-fb-forestsv2/",
            status="used",
            feature_count=len(peaks),
            resolution="~1.2 m/px (EPSG:3857 zoom-10 COG)",
            notes=(
                f"Canopy cover {payload['canopy_cover_pct']}%, "
                f"max height {payload['max_height_m']} m, {len(peaks)} peaks"
            ),
        )
    except Exception as exc:
        return None, SourceAttribution(
            id="meta_wri_chmv2",
            name="Meta / WRI Canopy Height Maps V2 (DINOv3)",
            role="vegetation",
            license="CC BY 4.0",
            attribution="© Meta & World Resources Institute (WRI)",
            url="https://registry.opendata.aws/dataforgood-fb-forestsv2/",
            status="error",
            notes=f"Unavailable ({type(exc).__name__}: {str(exc)[:140]})",
        )


def sample_chm_height(
    chm: dict[str, Any] | None, lon: float, lat: float, radius_px: int = 2
) -> float | None:
    """Return local max canopy height (m) around (lon, lat) from cached CHM grid."""
    if not chm or not chm.get("grid"):
        return None
    west, east = chm["west"], chm["east"]
    south, north = chm["south"], chm["north"]
    if not (west <= lon <= east and south <= lat <= north):
        return None
    w, h = chm["width"], chm["height"]
    gx = int((lon - west) / max(1e-9, east - west) * (w - 1))
    gy = int((north - lat) / max(1e-9, north - south) * (h - 1))
    grid = chm["grid"]
    best = 0.0
    for dy in range(-radius_px, radius_px + 1):
        yy = gy + dy
        if 0 <= yy < h:
            row = grid[yy]
            for dx in range(-radius_px, radius_px + 1):
                xx = gx + dx
                if 0 <= xx < w and row[xx] > best:
                    best = row[xx]
    return float(best) if best >= 2.0 else None
