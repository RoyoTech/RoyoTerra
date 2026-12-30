"""Core fusion engine: merges OSM, Overture, CHMv2, and DEM into local ENU meters.

Every output entity carries an explicit provenance label:
- "real": directly measured/mapped in source data (e.g., OSM footprints, trees, barriers, DEM)
- "estimated": derived from ML/satellite models or floor counts (e.g., Overture heights, CHMv2)
- "inferred": deterministic procedural completion (e.g., fallback height, roof pitch, front fence)
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon, box, shape
from shapely.ops import unary_union
from shapely.strtree import STRtree

from ..geo import LocalProjector
from ..models import ProvenanceLevel, SceneConfig, TerrainGrid
from ..providers.canopy import sample_chm_height

ROAD_WIDTH_DEFAULTS: dict[str, tuple[float, float]] = {
    # highway_type: (carriageway_width_m, sidewalk_width_m)
    "motorway": (16.0, 0.0),
    "trunk": (14.0, 2.5),
    "primary": (12.0, 3.0),
    "primary_link": (6.5, 2.0),
    "secondary": (10.5, 2.8),
    "secondary_link": (5.5, 1.8),
    "tertiary": (8.5, 2.5),
    "tertiary_link": (5.0, 1.6),
    "residential": (6.8, 2.2),
    "unclassified": (6.4, 2.0),
    "living_street": (4.5, 1.4),
    "service": (4.2, 0.8),
    "pedestrian": (4.5, 0.0),
    "footway": (2.0, 0.0),
    "path": (1.6, 0.0),
    "cycleway": (2.2, 0.0),
    "steps": (2.2, 0.0),
}

# Regional architectural color & roof priors (explicitly labeled provenance="inferred")
PROFILES: dict[str, dict[str, Any]] = {
    "latin_residential": {
        "wall_palette": [
            "#e8dfd1",
            "#ddd3c2",
            "#d9cbb6",
            "#e4c8a8",
            "#cfd8d3",
            "#dfd5c8",
            "#c8b8a6",
            "#e6d8cc",
            "#d3c6be",
            "#ebe4d8",
        ],
        "commercial_palette": ["#c7bfb4", "#d8d1c5", "#b8afa4", "#c9b7a3", "#8d9aa4"],
        "roof_palette": ["#6e645e", "#7c5848", "#5b5552", "#8b5d47", "#4f565e", "#7a6d62"],
        "house_height_range": (3.2, 6.2),
        "roof_weights": [("gable", 0.42), ("hip", 0.28), ("flat", 0.30)],
        "default_fence_kind": "fence",
    },
    "european_classic": {
        "wall_palette": [
            "#e9e0cf",
            "#e3d6c1",
            "#dfd2ba",
            "#efe6d7",
            "#d8cbb8",
            "#e5d8c8",
            "#ddd4c5",
            "#e8dcd0",
            "#d4c8b8",
            "#e2d4c2",
        ],
        "commercial_palette": ["#dcd0be", "#cabca8", "#e5dac9", "#b9ae9f"],
        "roof_palette": ["#4d5561", "#5a6270", "#464d58", "#655852", "#3f4650"],
        "house_height_range": (11.0, 18.5),
        "roof_weights": [("mansard", 0.55), ("gable", 0.25), ("flat", 0.20)],
        "default_fence_kind": "wall",
    },
    "global_mixed": {
        "wall_palette": [
            "#e4ddd2",
            "#d6d0c7",
            "#dad2c6",
            "#c9c4bc",
            "#d4cfc6",
            "#e0d5c8",
            "#cbd3d6",
            "#d8cfc2",
        ],
        "commercial_palette": ["#b8bec4", "#c7ccd1", "#a3aeb8", "#d0cbc4"],
        "roof_palette": ["#5e6166", "#6c635c", "#4e555c", "#7d5d4e", "#56595e"],
        "house_height_range": (3.8, 8.5),
        "roof_weights": [("flat", 0.45), ("gable", 0.32), ("hip", 0.23)],
        "default_fence_kind": "fence",
    },
}


def _stable_unit(seed: str) -> float:
    h = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(h[:4], "big") / 0xFFFFFFFF


def _parse_meters(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(val) and val > 0 else None
    s = str(val).strip().lower()
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    num = float(m.group(1))
    if "ft" in s or "feet" in s:
        num *= 0.3048
    elif "cm" in s:
        num *= 0.01
    return num if 0.5 <= num <= 450.0 else None


def _parse_int(val: Any) -> int | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        iv = int(round(val))
        return iv if 1 <= iv <= 150 else None
    m = re.search(r"(\d+)", str(val))
    if not m:
        return None
    iv = int(m.group(1))
    return iv if 1 <= iv <= 150 else None


def _pick_profile(cfg: SceneConfig) -> dict[str, Any]:
    if cfg.architectural_profile in PROFILES:
        return PROFILES[cfg.architectural_profile]
    cc = (cfg.country_code or "").upper()
    if cc in {"CL", "AR", "PE", "CO", "MX", "BR", "UY", "EC"}:
        return PROFILES["latin_residential"]
    if cc in {"FR", "ES", "IT", "DE", "PT", "GB", "BE", "NL", "AT", "CH"}:
        return PROFILES["european_classic"]
    lat = cfg.bbox.center[0]
    if -45 <= lat <= -10:
        return PROFILES["latin_residential"]
    if 38 <= lat <= 60:
        return PROFILES["european_classic"]
    return PROFILES["global_mixed"]


def _choose_weighted(choices: list[tuple[str, float]], u: float) -> str:
    acc = 0.0
    for name, w in choices:
        acc += w
        if u <= acc:
            return name
    return choices[-1][0]


def _geom_to_local_poly(geom: Polygon | MultiPolygon, projector: LocalProjector) -> Polygon | None:
    if isinstance(geom, MultiPolygon):
        geom = max(geom.geoms, key=lambda g: g.area)
    if not isinstance(geom, Polygon) or geom.is_empty:
        return None
    ext = [projector.to_local(x, y) for x, y in geom.exterior.coords]
    if len(ext) < 4:
        return None
    holes = []
    for ring in geom.interiors:
        hpts = [projector.to_local(x, y) for x, y in ring.coords]
        if len(hpts) >= 4:
            holes.append(hpts)
    poly = Polygon(ext, holes)
    if not poly.is_valid:
        poly = poly.buffer(0)
        if isinstance(poly, MultiPolygon):
            poly = max(poly.geoms, key=lambda g: g.area)
    if not isinstance(poly, Polygon) or poly.area < 4.0:
        return None
    return poly


def _osm_way_to_polygon(el: dict[str, Any], projector: LocalProjector) -> Polygon | None:
    geom = el.get("geometry")
    if geom and len(geom) >= 4:
        pts = [projector.to_local(p["lon"], p["lat"]) for p in geom]
        if pts[0] != pts[-1]:
            pts.append(pts[0])
        poly = Polygon(pts)
        if not poly.is_valid:
            poly = poly.buffer(0)
            if isinstance(poly, MultiPolygon):
                poly = max(poly.geoms, key=lambda g: g.area)
        if isinstance(poly, Polygon) and poly.area >= 3.0:
            return poly
    # Relation multipolygon support (outer rings)
    if el.get("type") == "relation":
        outers = []
        for m in el.get("members", []):
            if m.get("role") in ("outer", "") and m.get("geometry") and len(m["geometry"]) >= 3:
                pts = [projector.to_local(p["lon"], p["lat"]) for p in m["geometry"]]
                if pts[0] != pts[-1]:
                    pts.append(pts[0])
                if len(pts) >= 4:
                    p = Polygon(pts).buffer(0)
                    if isinstance(p, Polygon) and p.area >= 3.0:
                        outers.append(p)
        if outers:
            return max(outers, key=lambda g: g.area)
    return None


def _simplify_ring(coords: list[tuple[float, float]]) -> list[list[float]]:
    out = [[round(x, 2), round(y, 2)] for x, y in coords[:-1]]
    return out


def _resolve_building_height(
    seed: str,
    osm_tags: dict[str, Any],
    ov_props: dict[str, Any] | None,
    area_m2: float,
    btype: str,
    profile: dict[str, Any],
) -> tuple[float, ProvenanceLevel, str, int]:
    """Return (height_m, provenance, height_source, levels)."""
    u = _stable_unit(seed + ":h")

    # 1. Explicit OSM measured height
    h_osm = _parse_meters(osm_tags.get("height"))
    if h_osm:
        levels = _parse_int(osm_tags.get("building:levels")) or max(1, round(h_osm / 3.1))
        return (round(h_osm, 2), "real", "osm_height", levels)

    # 2. OSM building:levels
    lv_osm = _parse_int(osm_tags.get("building:levels"))
    if lv_osm:
        floor_h = 3.5 if btype in ("commercial", "retail", "school", "industrial") else 2.95
        return (round(lv_osm * floor_h + 0.45, 2), "estimated", "osm_levels", lv_osm)

    # 3. Overture fused height
    if ov_props and ov_props.get("height"):
        hv = float(ov_props["height"])
        if 2.2 <= hv <= 450.0:
            lv = (
                int(ov_props["num_floors"])
                if ov_props.get("num_floors")
                else max(1, round(hv / 3.1))
            )
            return (round(hv, 2), "estimated", "overture_height", lv)

    # 4. Overture num_floors
    if ov_props and ov_props.get("num_floors"):
        lv = int(ov_props["num_floors"])
        if 1 <= lv <= 120:
            floor_h = 3.4 if btype in ("commercial", "retail", "school") else 3.0
            return (round(lv * floor_h + 0.45, 2), "estimated", "overture_floors", lv)

    # 5. Deterministic footprint-area heuristic prior (explicitly INFERRED)
    lo, hi = profile["house_height_range"]
    if btype in ("garage", "shed", "roof", "carport", "kiosk"):
        h = 2.6 + u * 0.9
        return (round(h, 2), "inferred", "footprint_heuristic", 1)
    if btype in ("apartments",):
        h = max(hi + 3.0, 9.5 + u * 12.0)
        return (round(h, 2), "inferred", "footprint_heuristic", max(3, round(h / 3.0)))
    if btype in ("school", "civic", "public", "church"):
        h = 7.2 + u * 4.5
        return (round(h, 2), "inferred", "footprint_heuristic", max(2, round(h / 3.4)))
    if btype in ("industrial", "warehouse"):
        h = 5.5 + u * 3.8
        return (round(h, 2), "inferred", "footprint_heuristic", 1)
    if btype in ("commercial", "retail"):
        h = (lo + 0.8) + u * max(2.2, (hi - lo) * 0.9)
        return (round(h, 2), "inferred", "footprint_heuristic", max(1, round(h / 3.4)))
    # Residential house scale from footprint area
    if area_m2 > 280:
        h = lo + (hi - lo) * (0.45 + 0.55 * u)
    elif area_m2 > 140:
        h = lo + (hi - lo) * (0.2 + 0.7 * u)
    else:
        h = lo + (hi - lo) * (0.05 + 0.55 * u)
    return (round(h, 2), "inferred", "footprint_heuristic", max(1, round(h / 3.0)))


def _infer_building_type(
    osm_tags: dict[str, Any], ov_props: dict[str, Any] | None, area_m2: float
) -> str:
    raw = str(osm_tags.get("building") or "").lower()
    if raw and raw != "yes":
        return raw
    if osm_tags.get("amenity") == "school":
        return "school"
    if osm_tags.get("shop") or osm_tags.get("amenity") in (
        "restaurant",
        "cafe",
        "bar",
        "nightclub",
        "bank",
    ):
        return "commercial"
    if ov_props and ov_props.get("class"):
        return str(ov_props["class"]).lower()
    if ov_props and ov_props.get("subtype"):
        sub = str(ov_props["subtype"]).lower()
        if sub != "other":
            return sub
    if area_m2 < 24:
        return "shed"
    if area_m2 > 420:
        return "commercial"
    return "house"


def fuse_scene(
    cfg: SceneConfig,
    projector: LocalProjector,
    terrain: TerrainGrid,
    osm_elements: list[dict[str, Any]],
    overture_features: list[dict[str, Any]],
    chm_data: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build complete local-metric digital twin layers with full provenance."""
    profile = _pick_profile(cfg)
    width_m, depth_m = projector.bbox_extents_m(cfg.bbox)
    half_w, half_d = width_m * 0.5 + 18.0, depth_m * 0.5 + 18.0
    aoi_box = box(
        -width_m * 0.5 + 1.0, -depth_m * 0.5 + 1.0, width_m * 0.5 - 1.0, depth_m * 0.5 - 1.0
    )

    # --- 1. Parse OSM elements ---
    osm_buildings: list[tuple[str, Polygon, dict[str, Any]]] = []
    roads: list[dict[str, Any]] = []
    road_lines_for_fence: list[tuple[LineString, float, str]] = []
    road_corridor_geoms: list[Any] = []
    barriers: list[dict[str, Any]] = []
    osm_trees: list[dict[str, Any]] = []
    areas: list[dict[str, Any]] = []
    props: list[dict[str, Any]] = []

    for el in osm_elements:
        tags = el.get("tags") or {}
        etype = el.get("type")
        eid = f"osm_{etype}_{el['id']}"

        # Buildings
        if "building" in tags and etype in ("way", "relation"):
            poly = _osm_way_to_polygon(el, projector)
            if poly is not None:
                c = poly.centroid
                if abs(c.x) <= half_w and abs(c.y) <= half_d:
                    osm_buildings.append((eid, poly, tags))
            continue

        # Highways (roads, sidewalks, paths)
        if etype == "way" and "highway" in tags and el.get("geometry"):
            hw = tags["highway"]
            pts = [projector.to_local(p["lon"], p["lat"]) for p in el["geometry"]]
            if len(pts) < 2:
                continue
            ls = LineString(pts)
            if not ls.intersects(aoi_box):
                continue
            clipped = ls.intersection(aoi_box)
            clipped_parts: list[LineString] = []
            if isinstance(clipped, LineString) and clipped.length >= 1.5:
                clipped_parts.append(clipped)
            elif isinstance(clipped, MultiLineString):
                clipped_parts.extend([g for g in clipped.geoms if g.length >= 1.5])
            if not clipped_parts:
                continue
            default_w, default_sw = ROAD_WIDTH_DEFAULTS.get(hw, (6.0, 1.8))
            w_tag = _parse_meters(tags.get("width"))
            width = w_tag if w_tag else default_w
            lanes = _parse_int(tags.get("lanes"))
            if not w_tag and lanes and hw in ("primary", "secondary", "tertiary", "residential"):
                width = max(default_w * 0.75, lanes * 3.1)
            sw_tag = str(tags.get("sidewalk") or "").lower()
            sidewalk_w = 0.0 if sw_tag == "no" else default_sw
            name = tags.get("name", "")
            surface = tags.get(
                "surface", "asphalt" if hw not in ("footway", "path", "steps") else "concrete"
            )
            oneway = tags.get("oneway", "") in ("yes", "1", "true")
            for p_idx, part in enumerate(clipped_parts):
                p_coords = list(part.coords)
                elevated_pts = [
                    [round(x, 2), round(y, 2), round(terrain.sample(x, y), 2)] for x, y in p_coords
                ]
                roads.append(
                    {
                        "id": eid if p_idx == 0 else f"{eid}_{p_idx}",
                        "name": name,
                        "highway": hw,
                        "width_m": round(width, 2),
                        "sidewalk_width_m": round(sidewalk_w, 2),
                        "lanes": lanes or (2 if width >= 6.0 else 1),
                        "oneway": oneway,
                        "surface": surface,
                        "provenance": "real" if w_tag else "estimated",
                        "points": elevated_pts,
                    }
                )
                if hw in (
                    "primary",
                    "secondary",
                    "tertiary",
                    "residential",
                    "living_street",
                    "unclassified",
                ):
                    road_lines_for_fence.append((part, width * 0.5 + sidewalk_w, name))
                    road_corridor_geoms.append(part.buffer(width * 0.5 + 0.6))
            continue

        # Explicit barriers (fences, walls, hedges, gates)
        if "barrier" in tags:
            bkind = str(tags["barrier"]).lower()
            if etype == "way" and el.get("geometry") and len(el["geometry"]) >= 2:
                pts = [projector.to_local(p["lon"], p["lat"]) for p in el["geometry"]]
                h_tag = _parse_meters(tags.get("height"))
                default_bh = {
                    "wall": 2.2,
                    "fence": 1.85,
                    "hedge": 1.5,
                    "retaining_wall": 2.0,
                    "guard_rail": 0.9,
                }.get(bkind, 1.7)
                elev_pts = [
                    [round(x, 2), round(y, 2), round(terrain.sample(x, y), 2)] for x, y in pts
                ]
                barriers.append(
                    {
                        "id": eid,
                        "kind": bkind if bkind in ("wall", "fence", "hedge") else "fence",
                        "height_m": round(h_tag or default_bh, 2),
                        "provenance": "real",
                        "source": "osm_barrier",
                        "points": elev_pts,
                    }
                )
            elif etype == "node" and bkind in ("gate", "bollard"):
                x, y = projector.to_local(el["lon"], el["lat"])
                props.append(
                    {
                        "id": eid,
                        "kind": bkind,
                        "east": round(x, 2),
                        "north": round(y, 2),
                        "ground_y": round(terrain.sample(x, y), 2),
                        "name": tags.get("name", ""),
                        "provenance": "real",
                    }
                )
            continue

        # Trees (OSM nodes)
        if etype == "node" and tags.get("natural") == "tree":
            lon, lat = el["lon"], el["lat"]
            x, y = projector.to_local(lon, lat)
            if abs(x) > half_w or abs(y) > half_d:
                continue
            h_osm = _parse_meters(tags.get("height"))
            chm_h = sample_chm_height(chm_data, lon, lat, radius_px=2)
            u = _stable_unit(eid)
            if h_osm:
                th, prov, src = h_osm, "real", "osm_tree_height"
            elif chm_h:
                th, prov, src = max(3.2, min(22.0, chm_h)), "estimated", "meta_wri_chmv2"
            else:
                th, prov, src = 5.2 + u * 5.0, "inferred", "tree_heuristic"
            crown_tag = _parse_meters(tags.get("diameter_crown"))
            crown_r = (crown_tag * 0.5) if crown_tag else max(1.8, min(5.5, th * (0.34 + 0.08 * u)))
            osm_trees.append(
                {
                    "id": eid,
                    "east": round(x, 2),
                    "north": round(y, 2),
                    "ground_y": round(terrain.sample(x, y), 2),
                    "height_m": round(th, 2),
                    "crown_radius_m": round(crown_r, 2),
                    "trunk_radius_m": round(max(0.14, min(0.42, th * 0.028)), 2),
                    "species": tags.get("species") or tags.get("genus") or "",
                    "provenance": prov,
                    "source": src,
                    "variant": int(u * 4) % 4,
                }
            )
            continue

        # Street furniture & crossings (nodes)
        if etype == "node":
            hw_node = tags.get("highway")
            if hw_node in ("crossing", "stop", "traffic_signals", "bus_stop", "street_lamp"):
                x, y = projector.to_local(el["lon"], el["lat"])
                if abs(x) <= half_w and abs(y) <= half_d:
                    props.append(
                        {
                            "id": eid,
                            "kind": hw_node,
                            "east": round(x, 2),
                            "north": round(y, 2),
                            "ground_y": round(terrain.sample(x, y), 2),
                            "name": tags.get("name", ""),
                            "provenance": "real",
                        }
                    )
            elif tags.get("amenity") == "bench":
                x, y = projector.to_local(el["lon"], el["lat"])
                if abs(x) <= half_w and abs(y) <= half_d:
                    props.append(
                        {
                            "id": eid,
                            "kind": "bench",
                            "east": round(x, 2),
                            "north": round(y, 2),
                            "ground_y": round(terrain.sample(x, y), 2),
                            "name": "",
                            "provenance": "real",
                        }
                    )
            continue

        # Parks, swimming pools, pitches, plazas, grass
        if etype in ("way", "relation") and (
            tags.get("leisure") in ("park", "garden", "pitch", "swimming_pool", "playground")
            or tags.get("landuse") in ("grass", "meadow", "recreation_ground", "village_green")
            or tags.get("amenity") == "parking"
        ):
            poly = _osm_way_to_polygon(el, projector)
            if poly is not None:
                c = poly.centroid
                if abs(c.x) <= half_w and abs(c.y) <= half_d:
                    akind = (
                        tags.get("leisure") or tags.get("landuse") or tags.get("amenity") or "park"
                    )
                    areas.append(
                        {
                            "id": eid,
                            "kind": akind,
                            "name": tags.get("name", ""),
                            "ground_y": round(terrain.sample(c.x, c.y), 2),
                            "polygon": _simplify_ring(list(poly.exterior.coords)),
                            "provenance": "real",
                        }
                    )

    # --- 2. Fuse Overture buildings with OSM footprints (IoU matching) ---
    ov_polys: list[tuple[dict[str, Any], Polygon]] = []
    for feat in overture_features:
        try:
            g = shape(feat["geometry"])
            p = _geom_to_local_poly(g, projector)
            if p is not None:
                c = p.centroid
                if abs(c.x) <= half_w and abs(c.y) <= half_d:
                    ov_polys.append((feat, p))
        except Exception:
            continue

    ov_matched: set[int] = set()
    ov_tree = STRtree([p for _, p in ov_polys]) if ov_polys else None
    buildings: list[dict[str, Any]] = []
    building_polys_final: list[Polygon] = []

    def _emit_building(
        bid: str,
        poly: Polygon,
        osm_tags: dict[str, Any],
        ov_props: dict[str, Any] | None,
        fp_source: str,
    ) -> None:
        area = poly.area
        c = poly.centroid
        btype = _infer_building_type(osm_tags, ov_props, area)
        height_m, h_prov, h_src, levels = _resolve_building_height(
            bid, osm_tags, ov_props, area, btype, profile
        )
        u_col = _stable_unit(bid + ":col")
        u_roof = _stable_unit(bid + ":roof")

        # Facade & roof color
        wall_color = osm_tags.get("building:colour") or (ov_props or {}).get("facade_color")
        if not wall_color or not str(wall_color).startswith("#"):
            pal = (
                profile["commercial_palette"]
                if btype in ("commercial", "retail", "industrial", "warehouse", "school")
                else profile["wall_palette"]
            )
            wall_color = pal[int(u_col * len(pal)) % len(pal)]

        roof_color = osm_tags.get("roof:colour") or (ov_props or {}).get("roof_color")
        if not roof_color or not str(roof_color).startswith("#"):
            rpal = profile["roof_palette"]
            roof_color = rpal[int(u_roof * len(rpal)) % len(rpal)]

        explicit_roof = osm_tags.get("roof:shape") or (ov_props or {}).get("roof_shape")
        if explicit_roof:
            roof_shape = str(explicit_roof).lower()
            roof_prov: ProvenanceLevel = "real"
        elif btype in ("commercial", "retail", "industrial", "warehouse", "school", "apartments"):
            roof_shape = "flat"
            roof_prov = "inferred"
        else:
            roof_shape = _choose_weighted(profile["roof_weights"], u_roof)
            roof_prov = "inferred"

        # Base elevation = min terrain height under building corners (avoids floating on hills)
        corner_elevs = [terrain.sample(x, y) for x, y in list(poly.exterior.coords)[:-1]]
        base_y = min(corner_elevs) if corner_elevs else terrain.sample(c.x, c.y)
        max_corner_y = max(corner_elevs) if corner_elevs else base_y

        # Combine provenance for overall badge
        overall_prov: ProvenanceLevel = h_prov
        buildings.append(
            {
                "id": bid,
                "name": osm_tags.get("name", ""),
                "type": btype,
                "footprint_source": fp_source,
                "height_m": height_m,
                "height_source": h_src,
                "levels": levels,
                "roof_shape": roof_shape,
                "roof_provenance": roof_prov,
                "wall_color": wall_color,
                "roof_color": roof_color,
                "area_m2": round(area, 1),
                "centroid": [round(c.x, 2), round(c.y, 2)],
                "base_y": round(base_y, 2),
                "skirt_m": round(max(0.5, max_corner_y - base_y + 0.4), 2),
                "provenance": overall_prov,
                "polygon": _simplify_ring(list(poly.exterior.coords)),
                "holes": [_simplify_ring(list(h.coords)) for h in poly.interiors],
                "overture_datasets": (ov_props or {}).get("datasets", []),
            }
        )
        building_polys_final.append(poly)

    # First pass: all OSM buildings, enriched with matching Overture metadata
    for eid, poly, tags in osm_buildings:
        best_idx = -1
        best_iou = 0.0
        if ov_tree is not None:
            for idx in ov_tree.query(poly):
                cand = ov_polys[int(idx)][1]
                if not poly.intersects(cand):
                    continue
                inter = poly.intersection(cand).area
                union = poly.union(cand).area
                iou = inter / union if union > 0 else 0.0
                if iou > best_iou:
                    best_iou = iou
                    best_idx = int(idx)
        ov_props = None
        fp_src = "osm"
        if best_idx >= 0 and best_iou >= 0.25:
            ov_matched.add(best_idx)
            ov_props = ov_polys[best_idx][0]["properties"]
            fp_src = "osm+overture"
        _emit_building(eid, poly, tags, ov_props, fp_src)

    # Second pass: add Overture buildings missing from OSM (fills unmapped gaps worldwide!)
    osm_union = unary_union([p for _, p, _ in osm_buildings]) if osm_buildings else None
    for idx, (feat, poly) in enumerate(ov_polys):
        if idx in ov_matched:
            continue
        if osm_union is not None and osm_union.intersects(poly):
            overlap = osm_union.intersection(poly).area / max(1e-6, poly.area)
            if overlap > 0.35:
                continue
        _emit_building(f"ov_{feat['id'][:16]}", poly, {}, feat["properties"], "overture")

    # --- 3. Add unmapped Meta/WRI CHMv2 tree canopy peaks ---
    trees = list(osm_trees)
    road_union = unary_union(road_corridor_geoms) if road_corridor_geoms else None
    bldg_union = unary_union(building_polys_final) if building_polys_final else None
    existing_tree_pts = [(t["east"], t["north"]) for t in trees]

    if chm_data and chm_data.get("peaks"):
        for i, pk in enumerate(chm_data["peaks"]):
            px, py, ph = float(pk["east"]), float(pk["north"]), float(pk["height_m"])
            if ph < 3.0 or abs(px) > half_w or abs(py) > half_d:
                continue
            pt = Point(px, py)
            if bldg_union is not None and bldg_union.contains(pt):
                continue
            if road_union is not None and road_union.contains(pt):
                continue
            if any((px - tx) ** 2 + (py - ty) ** 2 < 4.5**2 for tx, ty in existing_tree_pts):
                continue
            u = _stable_unit(f"chm_{i}_{px:.1f}_{py:.1f}")
            trees.append(
                {
                    "id": f"chm_tree_{i}",
                    "east": round(px, 2),
                    "north": round(py, 2),
                    "ground_y": round(terrain.sample(px, py), 2),
                    "height_m": round(min(22.0, ph), 2),
                    "crown_radius_m": round(max(1.8, min(5.5, ph * (0.33 + 0.08 * u))), 2),
                    "trunk_radius_m": round(max(0.14, min(0.4, ph * 0.026)), 2),
                    "species": "",
                    "provenance": "estimated",
                    "source": "meta_wri_chmv2",
                    "variant": int(u * 4) % 4,
                }
            )
            existing_tree_pts.append((px, py))

    # --- 4. Inferred front-yard fences/rejas & perimeter walls (explicitly tagged "inferred") ---
    if cfg.infer_front_fences and road_lines_for_fence and bldg_union is not None:
        existing_barriers = [
            LineString([(p[0], p[1]) for p in b["points"]])
            for b in barriers
            if len(b["points"]) >= 2
        ]
        barrier_union = unary_union(existing_barriers).buffer(2.0) if existing_barriers else None
        for b in buildings:
            if b["type"] not in ("house", "residential", "detached", "semidetached_house"):
                continue
            if b["area_m2"] > 380 or b["height_m"] > 10.5:
                continue
            cx, cy = b["centroid"]
            pt = Point(cx, cy)
            # Find nearest residential/tertiary street
            best_road = None
            best_dist = 1e9
            for ls, corridor_r, _rname in road_lines_for_fence:
                d = ls.distance(pt) - corridor_r
                if d < best_dist:
                    best_dist = d
                    best_road = (ls, corridor_r)
            if best_road is None or not (3.5 <= best_dist <= 16.0):
                continue
            ls, corridor_r = best_road
            # Find closest point on building & on road centerline
            proj_d = ls.project(pt)
            r_pt = ls.interpolate(proj_d)
            vx, vy = r_pt.x - cx, r_pt.y - cy
            dist = math.hypot(vx, vy)
            if dist < 1e-3:
                continue
            ux, uy = vx / dist, vy / dist
            # Tangent parallel to street edge
            tx, ty = -uy, ux
            # Place front fence just outside sidewalk edge facing the house
            fence_dist = max(0.8, dist - corridor_r - 0.5)
            fx, fy = cx + ux * min(fence_dist, dist - 2.5), cy + uy * min(fence_dist, dist - 2.5)
            # Measure house half-width projected along street tangent
            proj_vals = [(p[0] - cx) * tx + (p[1] - cy) * ty for p in b["polygon"]]
            half_span = max(3.5, min(9.5, (max(proj_vals) - min(proj_vals)) * 0.48))
            p_start = (fx - tx * half_span, fy - ty * half_span)
            p_end = (fx + tx * half_span, fy + ty * half_span)
            seg = LineString([p_start, p_end])
            # Don't collide with roads, existing barriers, or other buildings
            if road_union is not None and road_union.intersects(seg):
                continue
            if barrier_union is not None and barrier_union.intersects(seg):
                continue
            if bldg_union.intersects(seg):
                continue
            u = _stable_unit(b["id"] + ":fence")
            # Split into two panels leaving a 1.6 m pedestrian/gate opening
            gap_pos = 0.32 + u * 0.36
            total_len = half_span * 2.0
            gap_half = 0.8 / max(1.0, total_len)
            a_end = max(0.08, gap_pos - gap_half)
            b_start = min(0.92, gap_pos + gap_half)
            kind = "wall" if (u < 0.38 or profile["default_fence_kind"] == "wall") else "fence"
            fh = round(1.65 + u * 0.55, 2)
            for suffix, t0, t1 in (("a", 0.0, a_end), ("b", b_start, 1.0)):
                if t1 - t0 < 0.12:
                    continue
                q0 = (
                    p_start[0] + (p_end[0] - p_start[0]) * t0,
                    p_start[1] + (p_end[1] - p_start[1]) * t0,
                )
                q1 = (
                    p_start[0] + (p_end[0] - p_start[0]) * t1,
                    p_start[1] + (p_end[1] - p_start[1]) * t1,
                )
                barriers.append(
                    {
                        "id": f"inf_fence_{b['id']}_{suffix}",
                        "kind": kind,
                        "height_m": fh,
                        "provenance": "inferred",
                        "source": "setback_inference",
                        "points": [
                            [
                                round(q0[0], 2),
                                round(q0[1], 2),
                                round(terrain.sample(q0[0], q0[1]), 2),
                            ],
                            [
                                round(q1[0], 2),
                                round(q1[1], 2),
                                round(terrain.sample(q1[0], q1[1]), 2),
                            ],
                        ],
                    }
                )

    # --- 5. Orient crosswalks perpendicular to nearest road & place street lamps ---
    road_only_lines = [
        (LineString([(p[0], p[1]) for p in r["points"]]), r["width_m"], r["sidewalk_width_m"])
        for r in roads
        if r["highway"] in ("primary", "secondary", "tertiary", "residential", "living_street")
    ]
    for p in props:
        if p["kind"] == "crossing" and road_only_lines:
            pt = Point(p["east"], p["north"])
            best = min(road_only_lines, key=lambda item: item[0].distance(pt))
            ls, rw, _ = best
            d = ls.project(pt)
            a = ls.interpolate(max(0.0, d - 2.0))
            b_pt = ls.interpolate(min(ls.length, d + 2.0))
            ang = math.atan2(b_pt.y - a.y, b_pt.x - a.x)
            p["heading_rad"] = round(ang, 4)
            p["width_m"] = round(rw, 2)

    # Add street lamps along major/residential roads (inferred, spaced ~34m)
    lamp_idx = 0
    for r in roads:
        if r["highway"] not in ("primary", "secondary", "tertiary", "residential"):
            continue
        if len(r["points"]) < 2:
            continue
        ls = LineString([(pt[0], pt[1]) for pt in r["points"]])
        if ls.length < 24.0:
            continue
        offset = r["width_m"] * 0.5 + 0.7
        step = 34.0 if r["highway"] != "primary" else 28.0
        dist = 14.0
        side = 1.0
        while dist < ls.length - 10.0:
            a = ls.interpolate(max(0.0, dist - 1.5))
            b_pt = ls.interpolate(min(ls.length, dist + 1.5))
            dx, dy = b_pt.x - a.x, b_pt.y - a.y
            ln = max(1e-6, math.hypot(dx, dy))
            nx, ny = -dy / ln, dx / ln
            mid = ls.interpolate(dist)
            lx = mid.x + nx * offset * side
            ly = mid.y + ny * offset * side
            if abs(lx) <= half_w - 8 and abs(ly) <= half_d - 8:
                pt_l = Point(lx, ly)
                if bldg_union is None or not bldg_union.contains(pt_l):
                    lamp_idx += 1
                    props.append(
                        {
                            "id": f"inf_lamp_{lamp_idx}",
                            "kind": "street_lamp",
                            "east": round(lx, 2),
                            "north": round(ly, 2),
                            "ground_y": round(terrain.sample(lx, ly), 2),
                            "heading_rad": round(math.atan2(-ny * side, -nx * side), 4),
                            "name": "",
                            "provenance": "inferred",
                        }
                    )
            dist += step
            side = -side

    # --- 6. Compute honest provenance stats ---
    def _tally(items: list[dict[str, Any]]) -> dict[str, int]:
        out = {"real": 0, "estimated": 0, "inferred": 0}
        for it in items:
            out[it.get("provenance", "inferred")] = out.get(it.get("provenance", "inferred"), 0) + 1
        return out

    # Resolve spawn point safely on nearest sidewalk/road outside any building
    sp = cfg.default_spawn or {}
    if "lat" in sp and "lon" in sp:
        sx, sy = projector.to_local(float(sp["lon"]), float(sp["lat"]))
    else:
        sx, sy = 0.0, 0.0
    spawn_pt = Point(sx, sy)
    if bldg_union is not None and bldg_union.contains(spawn_pt) and road_only_lines:
        nearest = min(road_only_lines, key=lambda item: item[0].distance(spawn_pt))
        proj = nearest[0].interpolate(nearest[0].project(spawn_pt))
        sx, sy = proj.x, proj.y

    return {
        "buildings": buildings,
        "roads": roads,
        "barriers": barriers,
        "trees": trees,
        "areas": areas,
        "props": props,
        "spawn_local": {
            "east": round(sx, 2),
            "north": round(sy, 2),
            "ground_y": round(terrain.sample(sx, sy), 2),
            "heading_deg": float(sp.get("heading_deg", 0.0)),
            "mode": str(sp.get("mode", "walk")),
        },
        "stats": {
            "buildings_total": len(buildings),
            "buildings_provenance": _tally(buildings),
            "buildings_by_height_source": {
                k: sum(1 for b in buildings if b["height_source"] == k)
                for k in sorted({b["height_source"] for b in buildings})
            },
            "buildings_by_footprint_source": {
                k: sum(1 for b in buildings if b["footprint_source"] == k)
                for k in sorted({b["footprint_source"] for b in buildings})
            },
            "roads_total": len(roads),
            "trees_total": len(trees),
            "trees_provenance": _tally(trees),
            "barriers_total": len(barriers),
            "barriers_provenance": _tally(barriers),
            "areas_total": len(areas),
            "props_total": len(props),
            "terrain_relief_m": round(terrain.max_elev_m - terrain.min_elev_m, 2),
            "area_width_m": round(width_m, 1),
            "area_depth_m": round(depth_m, 1),
        },
    }
