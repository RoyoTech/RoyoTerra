"""Local metric coordinate projection (WGS84 ↔ ENU meters) and quadkey utilities."""

from __future__ import annotations

import math

from pyproj import Transformer

from .models import BBox


class LocalProjector:
    """Accurate local metric East/North projection centered on a geographic origin.

    Uses an azimuthal equidistant projection centered at (origin_lat, origin_lon),
    giving sub-millimeter accuracy at neighborhood/district scale anywhere on Earth
    (including polar and southern hemisphere territories) without hardcoding UTM zones.
    """

    def __init__(self, origin_lat: float, origin_lon: float) -> None:
        self.origin_lat = origin_lat
        self.origin_lon = origin_lon
        local_crs = (
            f"+proj=aeqd +lat_0={origin_lat:.8f} +lon_0={origin_lon:.8f} "
            "+x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
        )
        self._fwd = Transformer.from_crs("EPSG:4326", local_crs, always_xy=True)
        self._inv = Transformer.from_crs(local_crs, "EPSG:4326", always_xy=True)

    def to_local(self, lon: float, lat: float) -> tuple[float, float]:
        """Return (east_m, north_m) from WGS84 (lon, lat)."""
        e, n = self._fwd.transform(lon, lat)
        return (float(e), float(n))

    def to_wgs84(self, east_m: float, north_m: float) -> tuple[float, float]:
        """Return (lon, lat) from local (east_m, north_m)."""
        lon, lat = self._inv.transform(east_m, north_m)
        return (float(lon), float(lat))

    def bbox_extents_m(self, bbox: BBox) -> tuple[float, float]:
        """Approximate (width_m, depth_m) covering the given bbox."""
        w, s = self.to_local(bbox.west, bbox.south)
        e, n = self.to_local(bbox.east, bbox.north)
        return (abs(e - w), abs(n - s))


def latlon_to_tile(lat: float, lon: float, zoom: int) -> tuple[int, int]:
    """Slippy Web Mercator XYZ tile coordinates for (lat, lon) at `zoom`."""
    lat_clamped = max(-85.05112878, min(85.05112878, lat))
    n = 1 << zoom
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat_clamped)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    x = max(0, min(n - 1, x))
    y = max(0, min(n - 1, y))
    return (x, y)


def tile_to_latlon_bounds(x: int, y: int, zoom: int) -> tuple[float, float, float, float]:
    """Return (west, south, east, north) WGS84 bounds of Web Mercator tile (x, y, zoom)."""
    n = 1 << zoom
    west = x / n * 360.0 - 180.0
    east = (x + 1) / n * 360.0 - 180.0
    north = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / n))))
    south = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * (y + 1) / n))))
    return (west, south, east, north)


def tile_to_quadkey(x: int, y: int, zoom: int) -> str:
    """Bing Maps quadkey string for XYZ tile (x, y) at `zoom`.

    Pattern aligned with VoxCity (MIT) open-data quadkey utilities.
    """
    digits: list[str] = []
    for i in range(zoom, 0, -1):
        digit = 0
        mask = 1 << (i - 1)
        if x & mask:
            digit += 1
        if y & mask:
            digit += 2
        digits.append(str(digit))
    return "".join(digits)


def quadkeys_for_bbox(bbox: BBox, zoom: int) -> list[str]:
    """Return sorted unique quadkeys covering `bbox` at `zoom`."""
    x0, y0 = latlon_to_tile(bbox.north, bbox.west, zoom)
    x1, y1 = latlon_to_tile(bbox.south, bbox.east, zoom)
    keys = {
        tile_to_quadkey(x, y, zoom)
        for x in range(min(x0, x1), max(x0, x1) + 1)
        for y in range(min(y0, y1), max(y0, y1) + 1)
    }
    return sorted(keys)
