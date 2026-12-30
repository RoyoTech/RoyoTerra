"""Standard glTF 2.0 (GLB) exporter using trimesh + mapbox-earcut.

Coordinate convention in exported GLB: glTF Y-up (+X = East, +Y = Up, +Z = South).
Opens directly in Blender, Godot, Unity, Unreal Engine, and web viewers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import trimesh
from shapely.geometry import Polygon

from ..models import TerrainGrid


def _hex_to_rgba(color: str, alpha: int = 255) -> list[int]:
    c = (color or "#cccccc").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return [200, 200, 200, alpha]
    try:
        return [int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), alpha]
    except ValueError:
        return [200, 200, 200, alpha]


def _enu_to_gltf(east: float, elev: float, north: float) -> list[float]:
    return [east, elev, -north]


def export_glb(terrain: TerrainGrid, fused: dict[str, Any], output_path: Path) -> dict[str, Any]:
    """Export terrain, buildings, trees, and barriers as a single binary glTF 2.0 file."""
    scene = trimesh.Scene()

    # 1. Terrain mesh
    cols, rows = terrain.cols, terrain.rows
    xs = np.linspace(-terrain.width_m * 0.5, terrain.width_m * 0.5, cols)
    ns = np.linspace(terrain.depth_m * 0.5, -terrain.depth_m * 0.5, rows)
    verts = []
    for r in range(rows):
        for c in range(cols):
            verts.append(_enu_to_gltf(float(xs[c]), float(terrain.heights[r][c]), float(ns[r])))
    faces = []
    for r in range(rows - 1):
        for c in range(cols - 1):
            i0 = r * cols + c
            i1 = i0 + 1
            i2 = (r + 1) * cols + c
            i3 = i2 + 1
            faces.append([i0, i2, i1])
            faces.append([i1, i2, i3])
    tmesh = trimesh.Trimesh(vertices=np.array(verts), faces=np.array(faces), process=False)
    tmesh.visual.face_colors = [122, 134, 118, 255]
    scene.add_geometry(tmesh, node_name="terrain")

    # 2. Buildings (extruded polygons, merged by batch for compact GLB)
    b_meshes: list[trimesh.Trimesh] = []
    for b in fused.get("buildings", []):
        pts = b.get("polygon") or []
        if len(pts) < 3:
            continue
        try:
            poly = Polygon([(p[0], p[1]) for p in pts])
            if not poly.is_valid:
                poly = poly.buffer(0)
            if not isinstance(poly, Polygon) or poly.area < 2.0:
                continue
            h = float(b["height_m"]) + float(b.get("skirt_m", 0.4))
            m = trimesh.creation.extrude_polygon(poly, height=h, engine="earcut")
            # Rotate Z-up ENU -> glTF Y-up: (x, y, z) -> (x, z + base_y - skirt, -y)
            v = m.vertices.copy()
            base_y = float(b.get("base_y", 0.0)) - float(b.get("skirt_m", 0.4))
            new_v = np.column_stack([v[:, 0], v[:, 2] + base_y, -v[:, 1]])
            m.vertices = new_v
            # Reverse face winding not needed because det([[1,0,0],[0,0,1],[0,-1,0]]) = +1
            m.visual.face_colors = _hex_to_rgba(b.get("wall_color", "#ded6c8"))
            b_meshes.append(m)
        except Exception:
            continue
    if b_meshes:
        scene.add_geometry(trimesh.util.concatenate(b_meshes), node_name="buildings")

    # 3. Trees (simple low-poly trunks + crowns)
    t_meshes: list[trimesh.Trimesh] = []
    for t in fused.get("trees", []):
        h = float(t["height_m"])
        cr = float(t["crown_radius_m"])
        tr = float(t["trunk_radius_m"])
        gy = float(t.get("ground_y", 0.0))
        gx, gz = float(t["east"]), -float(t["north"])
        trunk_h = h * 0.42
        trunk = trimesh.creation.cylinder(radius=tr, height=trunk_h, sections=6)
        trunk.apply_translation([gx, gy + trunk_h * 0.5, gz])
        # Rotate cylinder Z-up -> Y-up
        trunk.vertices = trunk.vertices[:, [0, 2, 1]]
        trunk.vertices[:, 1] = trunk.vertices[:, 1] - gx + gy + trunk_h * 0.5
        # Cleaner transform using matrix:
        trunk = trimesh.creation.cylinder(radius=tr, height=trunk_h, sections=6)
        rot = trimesh.transformations.rotation_matrix(np.pi * 0.5, [1, 0, 0])
        trunk.apply_transform(rot)
        trunk.apply_translation([gx, gy + trunk_h * 0.5, gz])
        trunk.visual.face_colors = [105, 79, 58, 255]

        crown = trimesh.creation.icosphere(subdivisions=1, radius=cr)
        crown.apply_scale([1.0, max(0.7, (h - trunk_h * 0.6) / max(1.0, cr * 2.0)), 1.0])
        crown.apply_translation([gx, gy + trunk_h + (h - trunk_h) * 0.42, gz])
        crown.visual.face_colors = [78, 122, 66, 255]
        t_meshes.extend([trunk, crown])
    if t_meshes:
        scene.add_geometry(trimesh.util.concatenate(t_meshes), node_name="trees")

    # 4. Barriers (walls / fences as thin extruded boxes)
    f_meshes: list[trimesh.Trimesh] = []
    for br in fused.get("barriers", []):
        pts = br.get("points") or []
        bh = float(br.get("height_m", 1.8))
        thick = 0.24 if br.get("kind") == "wall" else 0.1
        col = [168, 160, 148, 255] if br.get("kind") == "wall" else [68, 76, 82, 255]
        for i in range(len(pts) - 1):
            x0, n0, y0 = pts[i]
            x1, n1, y1 = pts[i + 1]
            dx, dn = x1 - x0, n1 - n0
            length = float(np.hypot(dx, dn))
            if length < 0.3:
                continue
            box = trimesh.creation.box(extents=[length, bh, thick])
            ang = float(np.arctan2(dn, dx))  # ENU angle
            rot = trimesh.transformations.rotation_matrix(ang, [0, 1, 0])
            box.apply_transform(rot)
            mid_y = (y0 + y1) * 0.5 + bh * 0.5
            box.apply_translation([(x0 + x1) * 0.5, mid_y, -(n0 + n1) * 0.5])
            box.visual.face_colors = col
            f_meshes.append(box)
    if f_meshes:
        scene.add_geometry(trimesh.util.concatenate(f_meshes), node_name="barriers")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    data = scene.export(file_type="glb")
    output_path.write_bytes(data)
    return {
        "file": output_path.name,
        "bytes": len(data),
        "geometries": len(scene.geometry),
    }
