"""Typed data contracts for RoyoTerra scenes and provenance tracking."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

ProvenanceLevel = Literal["real", "estimated", "inferred"]


@dataclass(frozen=True)
class BBox:
    """WGS84 geographic bounding box."""

    south: float
    west: float
    north: float
    east: float

    def __post_init__(self) -> None:
        if not (-90.0 <= self.south < self.north <= 90.0):
            raise ValueError(f"Invalid latitude range: south={self.south}, north={self.north}")
        if not (-180.0 <= self.west < self.east <= 180.0):
            raise ValueError(f"Invalid longitude range: west={self.west}, east={self.east}")

    @property
    def center(self) -> tuple[float, float]:
        return ((self.south + self.north) / 2.0, (self.west + self.east) / 2.0)

    def as_tuple(self) -> tuple[float, float, float, float]:
        """(west, south, east, north) order used by GIS tools."""
        return (self.west, self.south, self.east, self.north)

    def padded(self, meters: float) -> BBox:
        """Expand bounding box symmetrically by roughly `meters`."""
        import math

        mid_lat = math.radians(self.center[0])
        dlat = meters / 111_320.0
        dlon = meters / max(1.0, 111_320.0 * math.cos(mid_lat))
        return BBox(
            south=max(-89.9, self.south - dlat),
            west=max(-179.9, self.west - dlon),
            north=min(89.9, self.north + dlat),
            east=min(179.9, self.east + dlon),
        )

    def to_dict(self) -> dict[str, float]:
        return {"south": self.south, "west": self.west, "north": self.north, "east": self.east}


@dataclass(frozen=True)
class SourceAttribution:
    """Record of an open data source contributing to a reconstructed scene."""

    id: str
    name: str
    role: str
    license: str
    attribution: str
    url: str
    status: Literal["used", "empty", "skipped", "error"] = "used"
    feature_count: int = 0
    resolution: str | None = None
    notes: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TerrainGrid:
    """Local metric digital elevation grid (relative to `min_elev_m`)."""

    width_m: float
    depth_m: float
    cols: int
    rows: int
    # Row 0 = north edge, row rows-1 = south edge (matches raster/image convention).
    heights: list[list[float]]
    min_elev_m: float
    max_elev_m: float
    source_id: str
    provenance: ProvenanceLevel = "real"

    def sample(self, east_m: float, north_m: float) -> float:
        """Bilinear elevation sample in meters (relative to `min_elev_m`)."""
        u = (east_m + self.width_m * 0.5) / max(1e-6, self.width_m)
        v = (self.depth_m * 0.5 - north_m) / max(1e-6, self.depth_m)
        u = max(0.0, min(1.0, u))
        v = max(0.0, min(1.0, v))
        gx = u * (self.cols - 1)
        gy = v * (self.rows - 1)
        x0 = min(self.cols - 2, int(gx))
        y0 = min(self.rows - 2, int(gy))
        fx = gx - x0
        fy = gy - y0
        h00 = self.heights[y0][x0]
        h10 = self.heights[y0][x0 + 1]
        h01 = self.heights[y0 + 1][x0]
        h11 = self.heights[y0 + 1][x0 + 1]
        h0 = h00 * (1.0 - fx) + h10 * fx
        h1 = h01 * (1.0 - fx) + h11 * fx
        return h0 * (1.0 - fy) + h1 * fy

    def to_dict(self) -> dict[str, Any]:
        return {
            "width_m": round(self.width_m, 3),
            "depth_m": round(self.depth_m, 3),
            "cols": self.cols,
            "rows": self.rows,
            "min_elev_m": round(self.min_elev_m, 3),
            "max_elev_m": round(self.max_elev_m, 3),
            "relief_m": round(self.max_elev_m - self.min_elev_m, 3),
            "source_id": self.source_id,
            "provenance": self.provenance,
            "heights": [[round(h, 3) for h in row] for row in self.heights],
        }


@dataclass
class SceneConfig:
    """Territory build specification (universal, zero city-specific code)."""

    id: str
    name: str
    bbox: BBox
    description: str = ""
    region: str = ""
    country_code: str = ""
    architectural_profile: str = "auto"
    default_time_hour: float = 16.0
    local_utc_offset: float = 0.0
    default_spawn: dict[str, Any] = field(default_factory=dict)
    focus_corners: list[list[float]] = field(default_factory=list)
    elevation_provider: str = "auto"
    building_providers: list[str] = field(default_factory=lambda: ["osm", "overture"])
    canopy_provider: str = "meta_chmv2"
    aerial_provider: str = "eox_s2"
    streetview_providers: list[str] = field(
        default_factory=lambda: ["panoramax", "kartaview", "mapillary"]
    )
    infer_front_fences: bool = True
    export_glb: bool = True
    terrain_resolution: int = 64
