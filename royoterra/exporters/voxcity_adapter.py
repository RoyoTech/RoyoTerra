"""Optional VoxCity (MIT) interoperability adapter.

RoyoTerra does not force VoxCity's heavy Jupyter/PyVista dependency stack at install time,
but exports a ready-to-run VoxCity recipe JSON and helper for solar/SVF/GVI simulations.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..models import BBox


def write_voxcity_recipe(bbox: BBox, output_dir: Path, meshsize: float = 2.0) -> dict[str, Any]:
    """Write a VoxCity-compatible recipe JSON matching the exact RoyoTerra AOI."""
    recipe = {
        "rectangle_vertices": [
            [bbox.west, bbox.south],
            [bbox.west, bbox.north],
            [bbox.east, bbox.north],
            [bbox.east, bbox.south],
        ],
        "meshsize": meshsize,
        "building_source": "OpenStreetMap",
        "building_complementary_source": "Microsoft Building Footprints",
        "canopy_height_source": "High Resolution 1m Global Canopy Height Maps v2",
        "dem_source": "Copernicus DEM GLO-30",
        "land_cover_source": "ESA WorldCover",
        "axes_convention": "north,east,up",
        "note": (
            "Install `pip install 'royoterra[voxcity]'` to run solar irradiance, "
            "SVF, or GVI simulations on this exact AOI."
        ),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    out_file = output_dir / "voxcity_recipe.json"
    out_file.write_text(json.dumps(recipe, indent=2), encoding="utf-8")
    return recipe


def run_voxcity_export(bbox: BBox, output_dir: Path, meshsize: float = 2.0) -> Path:
    """Optional runtime hook requiring `voxcity` to be installed."""
    try:
        from voxcity.generator import get_voxcity  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "VoxCity is optional and not installed. Run: pip install 'royoterra[voxcity]'"
        ) from exc

    verts = [
        (bbox.west, bbox.south),
        (bbox.west, bbox.north),
        (bbox.east, bbox.north),
        (bbox.east, bbox.south),
    ]
    city = get_voxcity(verts, meshsize, output_dir=str(output_dir))
    out_path = output_dir / "voxcity_model.h5"
    if hasattr(city, "save"):
        city.save(str(out_path))
    return out_path
