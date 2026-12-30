"""Overture Maps building footprint & height provider (STAC-indexed S3 GeoParquet via DuckDB).

Zero accounts required:
1. Queries Overture's compact STAC `collections.parquet` index to locate the exact
   1-2 GeoParquet shard(s) intersecting `bbox` (takes ~1s).
2. Reads only the matching row groups from those shard(s) via HTTP Range pushdown.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import requests
from shapely import wkb
from shapely.geometry import mapping

from ..cache import USER_AGENT, cache_key, read_json_cache, write_json_cache
from ..models import BBox, SourceAttribution

STAC_CATALOG_URL = "https://stac.overturemaps.org/catalog.json"
FALLBACK_RELEASE = "2026-12-16.0"


def _latest_release(cache_dir: Path) -> str:
    cached = read_json_cache(cache_dir, "overture", "latest_release")
    if isinstance(cached, dict) and cached.get("release"):
        return str(cached["release"])
    try:
        resp = requests.get(STAC_CATALOG_URL, headers={"User-Agent": USER_AGENT}, timeout=12)
        resp.raise_for_status()
        data = resp.json()
        latest = data.get("latest")
        if not latest:
            for link in data.get("links", []):
                if link.get("rel") == "child" and link.get("title"):
                    latest = link["title"]
        if latest and isinstance(latest, str) and latest[0].isdigit():
            write_json_cache(cache_dir, "overture", "latest_release", {"release": latest})
            return latest
    except Exception:
        pass
    return FALLBACK_RELEASE


def _find_building_shards(con: duckdb.DuckDBPyConnection, release: str, bbox: BBox) -> list[str]:
    """Use Overture's STAC `collections.parquet` to pinpoint exact intersecting shards."""
    stac_pq = f"https://stac.overturemaps.org/{release}/collections.parquet"
    rows = con.execute(
        f"""
        SELECT assets.aws.href
        FROM read_parquet('{stac_pq}')
        WHERE collection = 'building'
          AND bbox.xmin <= {bbox.east}
          AND bbox.xmax >= {bbox.west}
          AND bbox.ymin <= {bbox.north}
          AND bbox.ymax >= {bbox.south}
        """
    ).fetchall()
    return [str(r[0]) for r in rows if r and r[0]]


def fetch_overture_buildings(
    bbox: BBox, cache_dir: Path, use_cache: bool = True
) -> tuple[list[dict[str, Any]], SourceAttribution]:
    """Query Overture Maps `theme=buildings` directly for `bbox` using STAC shard pruning."""
    release = _latest_release(cache_dir)
    key = cache_key(
        "overture_bldg_v2",
        release,
        f"{bbox.south:.6f}",
        f"{bbox.west:.6f}",
        f"{bbox.north:.6f}",
        f"{bbox.east:.6f}",
    )
    if use_cache:
        cached = read_json_cache(cache_dir, "overture", key)
        if isinstance(cached, dict) and "features" in cached:
            feats = cached["features"]
            with_h = sum(1 for f in feats if f["properties"].get("height"))
            with_fl = sum(1 for f in feats if f["properties"].get("num_floors"))
            return feats, SourceAttribution(
                id="overture_buildings",
                name=f"Overture Maps Buildings ({cached.get('release', release)})",
                role="buildings",
                license="ODbL 1.0 / CDLA-Permissive-2.0",
                attribution="© Overture Maps Foundation (OSM, Microsoft, Google, Esri)",
                url="https://overturemaps.org/",
                status="used" if feats else "empty",
                feature_count=len(feats),
                resolution="Multi-source fused building polygons + heights",
                notes=(
                    f"Cached: {len(feats)} footprints ({with_h} with height, {with_fl} with floors)"
                ),
            )

    pb = bbox.padded(25.0)
    con = duckdb.connect()
    try:
        con.execute("INSTALL spatial; LOAD spatial;")
        con.execute("INSTALL httpfs; LOAD httpfs;")
        con.execute("SET s3_region='us-west-2';")
        shards = _find_building_shards(con, release, pb)
        if not shards:
            return [], SourceAttribution(
                id="overture_buildings",
                name=f"Overture Maps Buildings ({release})",
                role="buildings",
                license="ODbL 1.0 / CDLA-Permissive-2.0",
                attribution="© Overture Maps Foundation",
                url="https://overturemaps.org/",
                status="empty",
                feature_count=0,
                notes="No matching STAC building shard found",
            )
        shard_list = ", ".join(f"'{s}'" for s in shards)
        query = f"""
            SELECT
                id,
                subtype,
                class,
                height,
                num_floors,
                roof_shape,
                roof_color,
                roof_material,
                facade_color,
                facade_material,
                sources,
                ST_AsWKB(geometry) AS geom_wkb
            FROM read_parquet([{shard_list}])
            WHERE bbox.xmin <= {pb.east}
              AND bbox.xmax >= {pb.west}
              AND bbox.ymin <= {pb.north}
              AND bbox.ymax >= {pb.south}
        """
        rows = con.execute(query).fetchall()
    except Exception as exc:
        return [], SourceAttribution(
            id="overture_buildings",
            name=f"Overture Maps Buildings ({release})",
            role="buildings",
            license="ODbL 1.0 / CDLA-Permissive-2.0",
            attribution="© Overture Maps Foundation",
            url="https://overturemaps.org/",
            status="error",
            feature_count=0,
            notes=f"Unavailable ({type(exc).__name__}: {str(exc)[:140]})",
        )
    finally:
        con.close()

    features: list[dict[str, Any]] = []
    for row in rows:
        (
            oid,
            subtype,
            bclass,
            height,
            num_floors,
            roof_shape,
            roof_color,
            roof_material,
            facade_color,
            facade_material,
            sources,
            geom_wkb,
        ) = row
        if geom_wkb is None:
            continue
        geom = wkb.loads(bytes(geom_wkb))
        if geom.is_empty:
            continue
        src_datasets: list[str] = []
        if sources:
            try:
                for s in sources:
                    ds = s.get("dataset") if isinstance(s, dict) else None
                    if ds and ds not in src_datasets:
                        src_datasets.append(str(ds))
            except Exception:
                pass
        features.append(
            {
                "id": str(oid),
                "geometry": mapping(geom),
                "properties": {
                    "subtype": subtype,
                    "class": bclass,
                    "height": float(height) if height is not None else None,
                    "num_floors": int(num_floors) if num_floors is not None else None,
                    "roof_shape": roof_shape,
                    "roof_color": roof_color,
                    "roof_material": roof_material,
                    "facade_color": facade_color,
                    "facade_material": facade_material,
                    "datasets": src_datasets,
                },
            }
        )

    write_json_cache(cache_dir, "overture", key, {"release": release, "features": features})
    with_height = sum(1 for f in features if f["properties"].get("height"))
    with_floors = sum(1 for f in features if f["properties"].get("num_floors"))
    return features, SourceAttribution(
        id="overture_buildings",
        name=f"Overture Maps Buildings ({release})",
        role="buildings",
        license="ODbL 1.0 / CDLA-Permissive-2.0",
        attribution="© Overture Maps Foundation (OSM, Microsoft, Google, Esri)",
        url="https://overturemaps.org/",
        status="used" if features else "empty",
        feature_count=len(features),
        resolution="Multi-source fused building polygons + heights",
        notes=(
            f"{len(features)} footprints from {len(shards)} STAC shard(s) "
            f"({with_height} with height, {with_floors} with floors)"
        ),
    )
