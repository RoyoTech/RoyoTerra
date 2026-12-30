"""End-to-end RoyoTerra build pipeline producing a self-describing scene package."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .cache import default_cache_dir
from .exporters.glb import export_glb
from .exporters.voxcity_adapter import write_voxcity_recipe
from .fusion.engine import fuse_scene
from .geo import LocalProjector
from .models import SceneConfig, SourceAttribution
from .providers.aerial import fetch_eox_aerial
from .providers.canopy import fetch_chmv2_canopy
from .providers.elevation import fetch_elevation
from .providers.osm import fetch_osm
from .providers.overture import fetch_overture_buildings
from .providers.streetview import probe_streetview


def build_scene(
    cfg: SceneConfig,
    output_root: Path,
    *,
    cache_dir: Path | None = None,
    use_cache: bool = True,
    verbose: bool = True,
) -> dict[str, Any]:
    """Fetch, fuse, export, and record full provenance for any territory on Earth."""
    t0 = time.perf_counter()
    cdir = cache_dir or default_cache_dir()
    scene_dir = output_root / cfg.id
    scene_dir.mkdir(parents=True, exist_ok=True)

    clat, clon = cfg.bbox.center
    projector = LocalProjector(clat, clon)
    sources: list[SourceAttribution] = []

    def _log(msg: str) -> None:
        if verbose:
            print(f"[royoterra:{cfg.id}] {msg}", flush=True)

    _log(f"Building '{cfg.name}' bbox={cfg.bbox.to_dict()}")

    # 1. Elevation (DEM)
    terrain, dem_attr = fetch_elevation(
        cfg.bbox,
        projector,
        cdir,
        provider=cfg.elevation_provider,
        resolution=cfg.terrain_resolution,
    )
    sources.append(dem_attr)
    _log(f"  DEM: {dem_attr.name} ({dem_attr.notes or dem_attr.status})")

    # 2. OpenStreetMap vectors & semantics
    osm_elements, osm_attr = fetch_osm(cfg.bbox, cdir, use_cache=use_cache)
    sources.append(osm_attr)
    _log(f"  OSM: {len(osm_elements)} elements ({osm_attr.notes})")

    # 3. Overture Maps fused buildings & heights
    overture_features: list[dict[str, Any]] = []
    if "overture" in cfg.building_providers:
        overture_features, ov_attr = fetch_overture_buildings(cfg.bbox, cdir, use_cache=use_cache)
        sources.append(ov_attr)
        _log(f"  Overture: {ov_attr.status} — {ov_attr.notes}")

    # 4. Meta / WRI Canopy Height Maps V2 (~1.2 m/px COG)
    chm_data = None
    if cfg.canopy_provider == "meta_chmv2":
        chm_data, chm_attr = fetch_chmv2_canopy(cfg.bbox, projector, cdir, use_cache=use_cache)
        sources.append(chm_attr)
        _log(f"  Canopy CHMv2: {chm_attr.status} — {chm_attr.notes}")

    # 5. Cacheable open aerial imagery (EOX Sentinel-2 Cloudless 2024, CC BY 4.0)
    aerial_meta: dict[str, Any] = {"available": False, "file": None}
    if cfg.aerial_provider == "eox_s2":
        aerial_path = scene_dir / "aerial.jpg"
        aer_attr = fetch_eox_aerial(cfg.bbox, aerial_path, cdir, zoom=15)
        sources.append(aer_attr)
        if aer_attr.status == "used" and aerial_path.exists():
            aerial_meta = {
                "available": True,
                "file": "aerial.jpg",
                "source_id": aer_attr.id,
                "license": aer_attr.license,
                "attribution": aer_attr.attribution,
            }
        _log(f"  Aerial EOX S2: {aer_attr.status}")

    # 6. Street-level imagery probe (Panoramax / KartaView / Mapillary)
    sv_data, sv_attrs = probe_streetview(cfg.bbox, cfg.streetview_providers)
    sources.extend(sv_attrs)
    _log(f"  Street imagery probe: {sv_data['total_images']} images found across enabled open APIs")

    # 7. Fusion into unified local-metric scene
    fused = fuse_scene(cfg, projector, terrain, osm_elements, overture_features, chm_data)
    _log(
        f"  Fused: {fused['stats']['buildings_total']} buildings, "
        f"{fused['stats']['roads_total']} roads, {fused['stats']['trees_total']} trees, "
        f"{fused['stats']['barriers_total']} barriers"
    )

    # 8. Optional GLB export
    glb_meta: dict[str, Any] | None = None
    if cfg.export_glb:
        glb_meta = export_glb(terrain, fused, scene_dir / "city.glb")
        _log(f"  Exported GLB: {glb_meta['file']} ({glb_meta['bytes'] / 1024:.1f} KB)")

    # 9. Optional VoxCity interop recipe
    write_voxcity_recipe(cfg.bbox, scene_dir)

    elapsed = round(time.perf_counter() - t0, 2)

    # Write individual data artifacts cleanly
    (scene_dir / "terrain.json").write_text(json.dumps(terrain.to_dict()), encoding="utf-8")
    (scene_dir / "streetview.json").write_text(json.dumps(sv_data, indent=2), encoding="utf-8")
    (scene_dir / "world.json").write_text(
        json.dumps(
            {
                "buildings": fused["buildings"],
                "roads": fused["roads"],
                "barriers": fused["barriers"],
                "trees": fused["trees"],
                "areas": fused["areas"],
                "props": fused["props"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # GeoJSON export of buildings for direct QGIS / GIS inspection
    bldg_geojson = {
        "type": "FeatureCollection",
        "properties": {"origin_wgs84": {"lat": clat, "lon": clon}, "crs_local": "aeqd_meters"},
        "features": [
            {
                "type": "Feature",
                "properties": {
                    k: b[k]
                    for k in (
                        "id",
                        "name",
                        "type",
                        "height_m",
                        "height_source",
                        "footprint_source",
                        "levels",
                        "roof_shape",
                        "provenance",
                        "area_m2",
                    )
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            list(projector.to_wgs84(p[0], p[1]))
                            for p in (b["polygon"] + [b["polygon"][0]])
                        ]
                    ],
                },
            }
            for b in fused["buildings"]
        ],
    }
    (scene_dir / "buildings.geojson").write_text(
        json.dumps(bldg_geojson, ensure_ascii=False), encoding="utf-8"
    )

    # Focus corners converted to local meters (if preset specifies exact lab block corners)
    focus_local = [[round(v, 2) for v in projector.to_local(c[0], c[1])] for c in cfg.focus_corners]

    manifest: dict[str, Any] = {
        "schema_version": "1.0.0",
        "engine": "RoyoTerra",
        "engine_version": "0.1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "build_seconds": elapsed,
        "id": cfg.id,
        "name": cfg.name,
        "description": cfg.description,
        "region": cfg.region,
        "country_code": cfg.country_code,
        "architectural_profile": cfg.architectural_profile,
        "axes": "east,north,up",
        "bbox": cfg.bbox.to_dict(),
        "origin_wgs84": {
            "lat": round(clat, 7),
            "lon": round(clon, 7),
            "min_elev_m": round(terrain.min_elev_m, 2),
        },
        "default_time_hour": cfg.default_time_hour,
        "local_utc_offset": cfg.local_utc_offset,
        "spawn": fused["spawn_local"],
        "focus_corners_local": focus_local,
        "files": {
            "terrain": "terrain.json",
            "world": "world.json",
            "buildings_geojson": "buildings.geojson",
            "streetview": "streetview.json",
            "glb": glb_meta["file"] if glb_meta else None,
            "aerial": aerial_meta["file"],
            "voxcity_recipe": "voxcity_recipe.json",
        },
        "aerial": aerial_meta,
        "glb": glb_meta,
        "streetview_summary": {
            "total_images": sv_data["total_images"],
            "providers": sv_data["providers"],
        },
        "stats": fused["stats"],
        "sources": [s.to_dict() for s in sources],
    }
    (scene_dir / "scene.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    _log(f"Done in {elapsed:.2f}s -> {scene_dir}")
    return manifest
