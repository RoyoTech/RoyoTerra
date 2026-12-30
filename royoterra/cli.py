"""Command-line interface for RoyoTerra."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

import requests

from .cache import USER_AGENT
from .models import BBox, SceneConfig
from .pipeline import build_scene

REPO_ROOT = Path(__file__).resolve().parent.parent
PRESETS_DIR = REPO_ROOT / "presets"


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
    return s[:48] or "custom_territory"


def _load_preset(name: str) -> SceneConfig:
    path = Path(name)
    if not path.exists():
        path = PRESETS_DIR / (name if name.endswith(".json") else f"{name}.json")
    if not path.exists():
        raise FileNotFoundError(f"Preset not found: {name}")
    data = json.loads(path.read_text(encoding="utf-8"))
    b = data["bbox"]
    prov = data.get("providers", {})
    return SceneConfig(
        id=data["id"],
        name=data["name"],
        description=data.get("description", ""),
        region=data.get("region", ""),
        country_code=data.get("country_code", ""),
        bbox=BBox(south=b["south"], west=b["west"], north=b["north"], east=b["east"]),
        architectural_profile=data.get("architectural_profile", "auto"),
        default_time_hour=float(data.get("default_time_hour", 16.0)),
        local_utc_offset=float(data.get("local_utc_offset", 0.0)),
        default_spawn=data.get("default_spawn", {}),
        focus_corners=data.get("focus_corners", []),
        elevation_provider=prov.get("elevation", "auto"),
        building_providers=prov.get("buildings", ["osm", "overture"]),
        canopy_provider=prov.get("canopy", "meta_chmv2"),
        aerial_provider=prov.get("aerial", "eox_s2"),
        streetview_providers=prov.get("streetview", ["panoramax", "kartaview", "mapillary"]),
    )


def _geocode_place(query: str, radius_m: float) -> tuple[BBox, str, str]:
    resp = requests.get(
        "https://nominatim.openstreetmap.org/search",
        params={"q": query, "format": "json", "limit": 1, "addressdetails": 1},
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    resp.raise_for_status()
    hits = resp.json()
    if not hits:
        raise ValueError(f"Could not geocode place: {query}")
    hit = hits[0]
    lat, lon = float(hit["lat"]), float(hit["lon"])
    cc = str((hit.get("address") or {}).get("country_code") or "").upper()
    dlat = radius_m / 111_320.0
    dlon = radius_m / max(1.0, 111_320.0 * math.cos(math.radians(lat)))
    bbox = BBox(south=lat - dlat, west=lon - dlon, north=lat + dlat, east=lon + dlon)
    return bbox, hit.get("display_name", query), cc


def _write_scene_index(out_root: Path) -> None:
    scenes = []
    for p in sorted(out_root.glob("*/scene.json")):
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
            scenes.append(
                {
                    "id": m["id"],
                    "name": m["name"],
                    "region": m.get("region", ""),
                    "stats": m.get("stats", {}),
                    "origin_wgs84": m.get("origin_wgs84", {}),
                    "path": f"./scenes/{m['id']}/scene.json",
                }
            )
        except Exception:
            continue
    (out_root / "index.json").write_text(
        json.dumps({"scenes": scenes}, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="royoterra",
        description="RoyoTerra — Universal 3D Digital Twin Generator from Open Geospatial Data",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list-presets", help="List available territory presets")
    p_list.set_defaults(cmd="list-presets")

    p_build = sub.add_parser("build", help="Generate a 3D digital twin scene package")
    p_build.add_argument("--preset", help="Preset name or path to JSON config")
    p_build.add_argument("--bbox", help="Bounding box as south,west,north,east (WGS84)")
    p_build.add_argument("--place", help="Any place name on Earth (geocoded via Nominatim)")
    p_build.add_argument(
        "--radius", type=float, default=180.0, help="Half-size in meters for --place"
    )
    p_build.add_argument("--id", help="Output scene identifier")
    p_build.add_argument("--name", help="Human-readable scene title")
    p_build.add_argument("--out", default="viewer/public/scenes", help="Output scenes directory")
    p_build.add_argument(
        "--elevation", default=None, choices=["auto", "copernicus", "terrarium", "flat"]
    )
    p_build.add_argument("--no-cache", action="store_true", help="Bypass local download cache")
    p_build.add_argument("--no-glb", action="store_true", help="Skip glTF 2.0 (city.glb) export")

    p_ins = sub.add_parser("inspect", help="Print provenance and metrics summary for a built scene")
    p_ins.add_argument("scene_dir", help="Path to built scene directory")

    args = parser.parse_args(argv)

    if args.cmd == "list-presets":
        for p in sorted(PRESETS_DIR.glob("*.json")):
            data = json.loads(p.read_text(encoding="utf-8"))
            print(f"  {data['id']:24s} — {data['name']} ({data.get('region', '')})")
        return 0

    if args.cmd == "inspect":
        sfile = Path(args.scene_dir) / "scene.json"
        if not sfile.exists():
            print(f"Missing {sfile}", file=sys.stderr)
            return 1
        m = json.loads(sfile.read_text(encoding="utf-8"))
        print(f"Scene: {m['name']} ({m['id']})")
        print(f"Origin: {m['origin_wgs84']}")
        print(f"Build time: {m['build_seconds']}s")
        print(f"Stats: {json.dumps(m['stats'], indent=2)}")
        print("Sources:")
        for s in m["sources"]:
            print(f"  [{s['status']:7s}] {s['name']} — {s['license']} ({s.get('notes', '')})")
        return 0

    if args.cmd == "build":
        if args.preset:
            cfg = _load_preset(args.preset)
        elif args.bbox:
            parts = [float(v.strip()) for v in args.bbox.split(",")]
            if len(parts) != 4:
                print("--bbox requires south,west,north,east", file=sys.stderr)
                return 2
            sid = args.id or _slugify(args.name or f"area_{parts[0]:.3f}_{parts[1]:.3f}")
            cfg = SceneConfig(
                id=sid,
                name=args.name or sid,
                bbox=BBox(south=parts[0], west=parts[1], north=parts[2], east=parts[3]),
            )
        elif args.place:
            bbox, display, cc = _geocode_place(args.place, args.radius)
            sid = args.id or _slugify(args.place)
            cfg = SceneConfig(
                id=sid,
                name=args.name or args.place,
                region=display,
                country_code=cc,
                bbox=bbox,
            )
        else:
            print("Provide one of --preset, --bbox, or --place", file=sys.stderr)
            return 2

        if args.elevation:
            cfg.elevation_provider = args.elevation
        if args.no_glb:
            cfg.export_glb = False

        out_root = Path(args.out)
        build_scene(cfg, out_root, use_cache=not args.no_cache, verbose=True)
        _write_scene_index(out_root)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
