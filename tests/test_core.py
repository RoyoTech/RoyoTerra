"""Unit tests for RoyoTerra core geometry, projection, fusion, and provenance contracts."""

from __future__ import annotations

from pathlib import Path

from royoterra.exporters.glb import export_glb
from royoterra.fusion.engine import fuse_scene
from royoterra.geo import LocalProjector, latlon_to_tile, quadkeys_for_bbox, tile_to_quadkey
from royoterra.models import BBox, SceneConfig
from royoterra.providers.elevation import flat_dem


def test_bbox_validation_and_padding() -> None:
    b = BBox(south=-33.505, west=-70.649, north=-33.503, east=-70.646)
    p = b.padded(20.0)
    assert p.south < b.south and p.north > b.north
    assert p.west < b.west and p.east > b.east


def test_local_projector_roundtrip_both_hemispheres() -> None:
    for lat, lon in [(-33.5044, -70.6480), (48.8866, 2.3414), (35.6595, 139.7005)]:
        proj = LocalProjector(lat, lon)
        e, n = proj.to_local(lon + 0.001, lat + 0.001)
        assert abs(e) > 50 and abs(n) > 80
        lon2, lat2 = proj.to_wgs84(e, n)
        assert abs(lon2 - (lon + 0.001)) < 1e-6
        assert abs(lat2 - (lat + 0.001)) < 1e-6


def test_quadkey_santiago() -> None:
    x, y = latlon_to_tile(-33.504, -70.647, 9)
    qk = tile_to_quadkey(x, y, 9)
    assert qk == "210231031"
    keys = quadkeys_for_bbox(BBox(-33.5055, -70.6496, -33.5033, -70.6463), 10)
    assert len(keys) == 1 and keys[0].startswith("210231031")


def test_fusion_provenance_dedup_and_glb(tmp_path: Path) -> None:
    bbox = BBox(south=-33.505, west=-70.649, north=-33.503, east=-70.647)
    proj = LocalProjector(*bbox.center)
    terrain, _ = flat_dem(bbox, proj, resolution=12)

    # Synthetic OSM building (no height) + matching Overture building (with height!)
    # plus a second unmapped Overture building, a road, a tree, and a real OSM fence
    osm_elements = [
        {
            "type": "way",
            "id": 1,
            "tags": {"building": "house"},
            "geometry": [
                {"lat": -33.5041, "lon": -70.6481},
                {"lat": -33.5041, "lon": -70.64795},
                {"lat": -33.50398, "lon": -70.64795},
                {"lat": -33.50398, "lon": -70.6481},
                {"lat": -33.5041, "lon": -70.6481},
            ],
        },
        {
            "type": "way",
            "id": 2,
            "tags": {"highway": "residential", "name": "Test Street"},
            "geometry": [
                {"lat": -33.50425, "lon": -70.6485},
                {"lat": -33.50425, "lon": -70.6475},
            ],
        },
        {
            "type": "way",
            "id": 3,
            "tags": {"barrier": "fence", "height": "1.9"},
            "geometry": [
                {"lat": -33.50415, "lon": -70.6481},
                {"lat": -33.50415, "lon": -70.64795},
            ],
        },
        {
            "type": "node",
            "id": 4,
            "lat": -33.50420,
            "lon": -70.64820,
            "tags": {"natural": "tree"},
        },
    ]

    overture_features = [
        {
            "id": "ov-match",
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [-70.6481, -33.5041],
                        [-70.64795, -33.5041],
                        [-70.64795, -33.50398],
                        [-70.6481, -33.50398],
                        [-70.6481, -33.5041],
                    ]
                ],
            },
            "properties": {"height": 6.4, "num_floors": 2, "datasets": ["Microsoft"]},
        },
        {
            "id": "ov-extra",
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [-70.6476, -33.5040],
                        [-70.64748, -33.5040],
                        [-70.64748, -33.5039],
                        [-70.6476, -33.5039],
                        [-70.6476, -33.5040],
                    ]
                ],
            },
            "properties": {"height": None, "num_floors": None, "datasets": ["Google"]},
        },
    ]

    cfg = SceneConfig(id="test_scene", name="Test Scene", bbox=bbox, country_code="CL")
    fused = fuse_scene(cfg, proj, terrain, osm_elements, overture_features, None)

    # Deduplicated: 1 matched OSM+Overture + 1 unmapped Overture = 2 total (NOT 3!)
    assert fused["stats"]["buildings_total"] == 2
    by_src = {b["footprint_source"]: b for b in fused["buildings"]}
    assert "osm+overture" in by_src and "overture" in by_src
    assert by_src["osm+overture"]["height_m"] == 6.4
    assert by_src["osm+overture"]["provenance"] == "estimated"
    assert by_src["overture"]["provenance"] == "inferred"

    # Real barrier kept
    assert any(b["provenance"] == "real" and b["kind"] == "fence" for b in fused["barriers"])
    # Tree included
    assert fused["stats"]["trees_total"] == 1

    # GLB export produces valid binary glTF magic header
    glb_path = tmp_path / "city.glb"
    meta = export_glb(terrain, fused, glb_path)
    assert meta["bytes"] > 1000
    assert glb_path.read_bytes()[:4] == b"glTF"
