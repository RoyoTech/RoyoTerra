"""Digital Elevation Model (DEM) providers: Copernicus GLO-30 COG & AWS Terrarium.

Anonymous HTTPS only — no API keys or accounts required.
COG tile naming pattern aligned with VoxCity (MIT).
"""

from __future__ import annotations

import io
import math
from pathlib import Path

import numpy as np
import rasterio
import requests
from PIL import Image
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds

from ..cache import USER_AGENT, cache_key, read_bytes_cache, write_bytes_cache
from ..geo import LocalProjector, latlon_to_tile, tile_to_latlon_bounds
from ..models import BBox, SourceAttribution, TerrainGrid

COPERNICUS_BASE = "https://copernicus-dem-30m.s3.amazonaws.com"
TERRARIUM_BASE = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium"


def _copernicus_tile_url(lat0: int, lon0: int) -> str:
    ns = "N" if lat0 >= 0 else "S"
    ew = "E" if lon0 >= 0 else "W"
    name = f"Copernicus_DSM_COG_10_{ns}{abs(lat0):02d}_00_{ew}{abs(lon0):03d}_00_DEM"
    return f"{COPERNICUS_BASE}/{name}/{name}.tif"


def fetch_copernicus_dem(
    bbox: BBox, projector: LocalProjector, resolution: int = 64
) -> tuple[TerrainGrid, SourceAttribution] | None:
    """Fetch a clipped elevation grid from Copernicus DEM GLO-30 COG via HTTP Range."""
    lat0 = math.floor(bbox.south)
    lon0 = math.floor(bbox.west)
    lat1 = math.floor(bbox.north)
    lon1 = math.floor(bbox.east)
    # Handle single-tile common case (districts rarely cross a 1-degree seam)
    tiles = [(la, lo) for la in range(lat0, lat1 + 1) for lo in range(lon0, lon1 + 1)]
    if len(tiles) > 4:
        return None

    width_m, depth_m = projector.bbox_extents_m(bbox)
    env = rasterio.Env(
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
        GDAL_HTTP_TIMEOUT="20",
        GDAL_HTTP_MAX_RETRY="2",
    )
    try:
        with env:
            # Sample across a regular local ENU grid (north-to-south rows, west-to-east cols)
            easts = np.linspace(-width_m * 0.5, width_m * 0.5, resolution)
            norths = np.linspace(depth_m * 0.5, -depth_m * 0.5, resolution)
            grid = np.full((resolution, resolution), np.nan, dtype=np.float64)

            for la, lo in tiles:
                url = f"/vsicurl/{_copernicus_tile_url(la, lo)}"
                with rasterio.open(url) as src:
                    wb, sb, eb, nb = transform_bounds(
                        "EPSG:4326", src.crs, bbox.west, bbox.south, bbox.east, bbox.north
                    )
                    # Add 2-pixel padding for smooth bilinear interpolation at edges
                    pad_x = abs(src.transform.a) * 2.0
                    pad_y = abs(src.transform.e) * 2.0
                    win = from_bounds(
                        wb - pad_x, sb - pad_y, eb + pad_x, nb + pad_y, transform=src.transform
                    )
                    win = win.intersection(rasterio.windows.Window(0, 0, src.width, src.height))
                    if win.width < 1 or win.height < 1:
                        continue
                    arr = src.read(1, window=win, boundless=False).astype(np.float64)
                    if src.nodata is not None:
                        arr[arr == src.nodata] = np.nan
                    w_tr = src.window_transform(win)
                    inv = ~w_tr
                    for r_idx, n_m in enumerate(norths):
                        for c_idx, e_m in enumerate(easts):
                            lon, lat = projector.to_wgs84(float(e_m), float(n_m))
                            if not (lo <= lon <= lo + 1 and la <= lat <= la + 1):
                                continue
                            fx, fy = inv * (lon, lat)
                            fx -= 0.5
                            fy -= 0.5
                            if fx < 0 or fy < 0 or fx > arr.shape[1] - 1 or fy > arr.shape[0] - 1:
                                continue
                            x0 = min(arr.shape[1] - 2, int(fx))
                            y0 = min(arr.shape[0] - 2, int(fy))
                            dx, dy = fx - x0, fy - y0
                            vals = [
                                arr[y0, x0],
                                arr[y0, x0 + 1],
                                arr[y0 + 1, x0],
                                arr[y0 + 1, x0 + 1],
                            ]
                            if any(np.isnan(v) for v in vals):
                                continue
                            top = vals[0] * (1.0 - dx) + vals[1] * dx
                            bot = vals[2] * (1.0 - dx) + vals[3] * dx
                            grid[r_idx, c_idx] = top * (1.0 - dy) + bot * dy

            if np.isnan(grid).all():
                return None
            # Fill any seam NaNs with nearest valid elevation
            valid_mean = float(np.nanmean(grid))
            grid = np.where(np.isnan(grid), valid_mean, grid)
            min_e = float(np.min(grid))
            max_e = float(np.max(grid))
            rel = grid - min_e
            terrain = TerrainGrid(
                width_m=width_m,
                depth_m=depth_m,
                cols=resolution,
                rows=resolution,
                heights=rel.tolist(),
                min_elev_m=min_e,
                max_elev_m=max_e,
                source_id="copernicus_dem_glo30",
                provenance="real",
            )
            attr = SourceAttribution(
                id="copernicus_dem_glo30",
                name="Copernicus DEM GLO-30",
                role="elevation",
                license="Copernicus DEM Open License",
                attribution="© ESA, European Union, DLR, Airbus",
                url="https://registry.opendata.aws/copernicus-dem/",
                status="used",
                feature_count=resolution * resolution,
                resolution="30 m (EGM2008 orthometric)",
                notes=f"Elevation range {min_e:.1f}–{max_e:.1f} m (relief {max_e - min_e:.1f} m)",
            )
            return terrain, attr
    except Exception:
        return None


def fetch_terrarium_dem(
    bbox: BBox, projector: LocalProjector, cache_dir: Path, resolution: int = 64, zoom: int = 15
) -> tuple[TerrainGrid, SourceAttribution]:
    """Fetch terrain elevation from AWS Open Data Terrarium PNG tiles."""
    x0, y0 = latlon_to_tile(bbox.north, bbox.west, zoom)
    x1, y1 = latlon_to_tile(bbox.south, bbox.east, zoom)
    tx_min, tx_max = min(x0, x1), max(x0, x1)
    ty_min, ty_max = min(y0, y1), max(y0, y1)

    tiles_w = (tx_max - tx_min + 1) * 256
    tiles_h = (ty_max - ty_min + 1) * 256
    mosaic = np.zeros((tiles_h, tiles_w), dtype=np.float64)

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    for ty in range(ty_min, ty_max + 1):
        for tx in range(tx_min, tx_max + 1):
            key = cache_key("terrarium", str(zoom), str(tx), str(ty))
            raw = read_bytes_cache(cache_dir, "terrarium", key, ".png")
            if raw is None:
                url = f"{TERRARIUM_BASE}/{zoom}/{tx}/{ty}.png"
                resp = session.get(url, timeout=20)
                resp.raise_for_status()
                raw = resp.content
                write_bytes_cache(cache_dir, "terrarium", key, raw, ".png")
            arr = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"), dtype=np.float64)
            elev = (arr[:, :, 0] * 256.0 + arr[:, :, 1] + arr[:, :, 2] / 256.0) - 32768.0
            ox = (tx - tx_min) * 256
            oy = (ty - ty_min) * 256
            mosaic[oy : oy + 256, ox : ox + 256] = elev

    tw, _, _, tn = tile_to_latlon_bounds(tx_min, ty_min, zoom)
    _, ts, te, _ = tile_to_latlon_bounds(tx_max, ty_max, zoom)
    width_m, depth_m = projector.bbox_extents_m(bbox)
    easts = np.linspace(-width_m * 0.5, width_m * 0.5, resolution)
    norths = np.linspace(depth_m * 0.5, -depth_m * 0.5, resolution)
    grid = np.zeros((resolution, resolution), dtype=np.float64)

    def _merc_y(lat_deg: float) -> float:
        r = math.radians(max(-85.05112878, min(85.05112878, lat_deg)))
        return math.log(math.tan(math.pi / 4.0 + r / 2.0))

    my_n, my_s = _merc_y(tn), _merc_y(ts)
    for r_idx, n_m in enumerate(norths):
        for c_idx, e_m in enumerate(easts):
            lon, lat = projector.to_wgs84(float(e_m), float(n_m))
            u = (lon - tw) / max(1e-9, te - tw)
            v = (my_n - _merc_y(lat)) / max(1e-9, my_n - my_s)
            px = max(0.0, min(tiles_w - 1.001, u * (tiles_w - 1)))
            py = max(0.0, min(tiles_h - 1.001, v * (tiles_h - 1)))
            ix, iy = int(px), int(py)
            fx, fy = px - ix, py - iy
            top = mosaic[iy, ix] * (1.0 - fx) + mosaic[iy, ix + 1] * fx
            bot = mosaic[iy + 1, ix] * (1.0 - fx) + mosaic[iy + 1, ix + 1] * fx
            grid[r_idx, c_idx] = top * (1.0 - fy) + bot * fy

    min_e = float(np.min(grid))
    max_e = float(np.max(grid))
    terrain = TerrainGrid(
        width_m=width_m,
        depth_m=depth_m,
        cols=resolution,
        rows=resolution,
        heights=(grid - min_e).tolist(),
        min_elev_m=min_e,
        max_elev_m=max_e,
        source_id="aws_terrarium",
        provenance="real",
    )
    attr = SourceAttribution(
        id="aws_terrarium",
        name="AWS Open Data Terrain Tiles (Terrarium)",
        role="elevation",
        license="Public Open Data (composite: SRTM/GMTED/ETOPO1)",
        attribution="Mapzen / AWS Open Data Terrain Tiles",
        url="https://registry.opendata.aws/terrain-tiles/",
        status="used",
        feature_count=resolution * resolution,
        resolution=f"Web Mercator z={zoom} (~5 m interpolated from ~30 m DEM)",
        notes=f"Elevation range {min_e:.1f}–{max_e:.1f} m (relief {max_e - min_e:.1f} m)",
    )
    return terrain, attr


def flat_dem(
    bbox: BBox, projector: LocalProjector, resolution: int = 16
) -> tuple[TerrainGrid, SourceAttribution]:
    """Deterministic flat ground plane for offline tests or fallback."""
    width_m, depth_m = projector.bbox_extents_m(bbox)
    grid = [[0.0 for _ in range(resolution)] for _ in range(resolution)]
    return (
        TerrainGrid(
            width_m=width_m,
            depth_m=depth_m,
            cols=resolution,
            rows=resolution,
            heights=grid,
            min_elev_m=0.0,
            max_elev_m=0.0,
            source_id="flat_fallback",
            provenance="inferred",
        ),
        SourceAttribution(
            id="flat_fallback",
            name="Flat Datum Fallback",
            role="elevation",
            license="N/A",
            attribution="Synthetic flat ground plane",
            url="",
            status="skipped",
            notes="No remote DEM used",
        ),
    )


def fetch_elevation(
    bbox: BBox,
    projector: LocalProjector,
    cache_dir: Path,
    provider: str = "auto",
    resolution: int = 64,
) -> tuple[TerrainGrid, SourceAttribution]:
    """Dispatch elevation provider cleanly by config."""
    if provider == "flat":
        return flat_dem(bbox, projector, resolution=max(8, min(resolution, 32)))
    if provider in ("auto", "copernicus"):
        res = fetch_copernicus_dem(bbox, projector, resolution=resolution)
        if res is not None:
            return res
        if provider == "copernicus":
            raise RuntimeError("Copernicus DEM GLO-30 failed for requested bbox.")
    return fetch_terrarium_dem(bbox, projector, cache_dir, resolution=resolution)
