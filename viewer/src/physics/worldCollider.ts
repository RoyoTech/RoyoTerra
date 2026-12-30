import type { BarrierFeature, BuildingFeature, PropFeature, RoadFeature, TerrainData, TreeFeature } from "../types";

export interface SegmentCollider {
  ax: number;
  az: number;
  bx: number;
  bz: number;
  halfThick: number;
  kind: "building" | "wall" | "fence" | "hedge";
  id: string;
}

export interface CylinderCollider {
  x: number;
  z: number;
  radius: number;
  kind: "tree" | "pole";
  id: string;
}

interface RoadBand {
  ax: number;
  az: number;
  bx: number;
  bz: number;
  roadHalfW: number;
  sidewalkOuterW: number;
}

/**
 * Real-time physical collision & terrain/curb elevation resolver.
 * Uses Three.js world axes: +X = East, +Y = Up, +Z = South (= -North).
 */
export class WorldCollider {
  readonly terrain: TerrainData;
  private segments: SegmentCollider[] = [];
  private cylinders: CylinderCollider[] = [];
  private roadBands: RoadBand[] = [];
  private buildingPolys: { id: string; pts: [number, number][]; minX: number; maxX: number; minZ: number; maxZ: number }[] = [];
  readonly halfW: number;
  readonly halfD: number;
  collisionEvents = 0;

  constructor(
    terrain: TerrainData,
    buildings: BuildingFeature[],
    barriers: BarrierFeature[],
    trees: TreeFeature[],
    roads: RoadFeature[],
    props: PropFeature[]
  ) {
    this.terrain = terrain;
    this.halfW = terrain.width_m * 0.5 - 1.5;
    this.halfD = terrain.depth_m * 0.5 - 1.5;

    // Building footprint wall segments + point-in-polygon backup
    for (const b of buildings) {
      const poly = b.polygon;
      if (poly.length < 3) continue;
      let minX = Infinity, maxX = -Infinity, minZ = Infinity, maxZ = -Infinity;
      const pts: [number, number][] = poly.map(([e, n]) => {
        const x = e;
        const z = -n;
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (z < minZ) minZ = z;
        if (z > maxZ) maxZ = z;
        return [x, z];
      });
      this.buildingPolys.push({ id: b.id, pts, minX, maxX, minZ, maxZ });
      for (let i = 0; i < pts.length; i++) {
        const a = pts[i];
        const c = pts[(i + 1) % pts.length];
        this.segments.push({
          ax: a[0], az: a[1], bx: c[0], bz: c[1],
          halfThick: 0.14, kind: "building", id: b.id,
        });
      }
    }

    // Barriers (fences / rejas, masonry walls, hedges)
    for (const br of barriers) {
      const thick = br.kind === "wall" ? 0.18 : 0.1;
      for (let i = 0; i < br.points.length - 1; i++) {
        const a = br.points[i];
        const c = br.points[i + 1];
        this.segments.push({
          ax: a[0], az: -a[1], bx: c[0], bz: -c[1],
          halfThick: thick, kind: br.kind, id: br.id,
        });
      }
    }

    // Trees (trunk collision cylinders)
    for (const t of trees) {
      this.cylinders.push({
        x: t.east, z: -t.north,
        radius: Math.max(0.18, t.trunk_radius_m),
        kind: "tree", id: t.id,
      });
    }

    // Poles & signs
    for (const p of props) {
      if (p.kind === "street_lamp" || p.kind === "traffic_signals" || p.kind === "stop") {
        this.cylinders.push({ x: p.east, z: -p.north, radius: 0.18, kind: "pole", id: p.id });
      }
    }

    // Road & raised sidewalk zones for curb step-up height
    for (const r of roads) {
      if (r.sidewalk_width_m <= 0.1) continue;
      for (let i = 0; i < r.points.length - 1; i++) {
        const a = r.points[i];
        const c = r.points[i + 1];
        this.roadBands.push({
          ax: a[0], az: -a[1], bx: c[0], bz: -c[1],
          roadHalfW: r.width_m * 0.5,
          sidewalkOuterW: r.width_m * 0.5 + r.sidewalk_width_m,
        });
      }
    }
  }

  get counts() {
    return {
      segments: this.segments.length,
      cylinders: this.cylinders.length,
      buildings: this.buildingPolys.length,
      collisions: this.collisionEvents,
    };
  }

  sampleTerrainY(x: number, z: number): number {
    const t = this.terrain;
    const u = Math.max(0, Math.min(1, (x + t.width_m * 0.5) / Math.max(1e-6, t.width_m)));
    const v = Math.max(0, Math.min(1, (z + t.depth_m * 0.5) / Math.max(1e-6, t.depth_m)));
    const gx = u * (t.cols - 1);
    const gy = v * (t.rows - 1);
    const x0 = Math.min(t.cols - 2, Math.floor(gx));
    const y0 = Math.min(t.rows - 2, Math.floor(gy));
    const fx = gx - x0;
    const fy = gy - y0;
    const h00 = t.heights[y0][x0];
    const h10 = t.heights[y0][x0 + 1];
    const h01 = t.heights[y0 + 1][x0];
    const h11 = t.heights[y0 + 1][x0 + 1];
    return (h00 * (1 - fx) + h10 * fx) * (1 - fy) + (h01 * (1 - fx) + h11 * fx) * fy;
  }

  /** Ground elevation including raised sidewalk curb (+0.16m) when outside roadway asphalt. */
  sampleWalkableY(x: number, z: number): number {
    const base = this.sampleTerrainY(x, z);
    let inRoad = false;
    let onSidewalk = false;
    for (const rb of this.roadBands) {
      const d = pointToSegmentDist(x, z, rb.ax, rb.az, rb.bx, rb.bz);
      if (d < rb.roadHalfW) {
        inRoad = true;
        break;
      }
      if (d <= rb.sidewalkOuterW) {
        onSidewalk = true;
      }
    }
    if (inRoad) return base + 0.04;
    if (onSidewalk) return base + 0.2;
    return base;
  }

  /** Push capsule (x, z, radius) cleanly out of walls, fences, buildings, trees, and poles. */
  resolve(x: number, z: number, radius = 0.42): { x: number; z: number; hit: boolean; hitKind: string | null } {
    let rx = Math.max(-this.halfW, Math.min(this.halfW, x));
    let rz = Math.max(-this.halfD, Math.min(this.halfD, z));
    let hit = rx !== x || rz !== z;
    let hitKind: string | null = hit ? "boundary" : null;

    // Two relaxation passes ensure smooth sliding in tight corners
    for (let iter = 0; iter < 2; iter++) {
      for (const s of this.segments) {
        const res = closestPointOnSegment(rx, rz, s.ax, s.az, s.bx, s.bz);
        const dx = rx - res.cx;
        const dz = rz - res.cz;
        const distSq = dx * dx + dz * dz;
        const minD = radius + s.halfThick;
        if (distSq < minD * minD) {
          const dist = Math.sqrt(distSq);
          if (dist > 1e-5) {
            const push = minD - dist;
            rx += (dx / dist) * push;
            rz += (dz / dist) * push;
          } else {
            const ex = s.bx - s.ax;
            const ez = s.bz - s.az;
            const el = Math.hypot(ex, ez) || 1;
            rx += (-ez / el) * minD;
            rz += (ex / el) * minD;
          }
          hit = true;
          hitKind = s.kind;
        }
      }

      for (const c of this.cylinders) {
        const dx = rx - c.x;
        const dz = rz - c.z;
        const distSq = dx * dx + dz * dz;
        const minD = radius + c.radius;
        if (distSq < minD * minD) {
          const dist = Math.sqrt(distSq) || 1e-4;
          const push = minD - dist;
          rx += (dx / dist) * push;
          rz += (dz / dist) * push;
          hit = true;
          hitKind = c.kind;
        }
      }
    }

    if (hit) this.collisionEvents++;
    return { x: rx, z: rz, hit, hitKind };
  }

  /** Point-in-building check (useful for safe spawning and tests). */
  isInsideBuilding(x: number, z: number): boolean {
    for (const bp of this.buildingPolys) {
      if (x < bp.minX || x > bp.maxX || z < bp.minZ || z > bp.maxZ) continue;
      if (pointInPolygon(x, z, bp.pts)) return true;
    }
    return false;
  }
}

function closestPointOnSegment(px: number, pz: number, ax: number, az: number, bx: number, bz: number) {
  const abx = bx - ax;
  const abz = bz - az;
  const lenSq = abx * abx + abz * abz;
  const t = lenSq > 1e-8 ? Math.max(0, Math.min(1, ((px - ax) * abx + (pz - az) * abz) / lenSq)) : 0;
  return { cx: ax + abx * t, cz: az + abz * t };
}

function pointToSegmentDist(px: number, pz: number, ax: number, az: number, bx: number, bz: number): number {
  const res = closestPointOnSegment(px, pz, ax, az, bx, bz);
  return Math.hypot(px - res.cx, pz - res.cz);
}

function pointInPolygon(px: number, pz: number, pts: [number, number][]): boolean {
  let inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const xi = pts[i][0], zi = pts[i][1];
    const xj = pts[j][0], zj = pts[j][1];
    const intersect = zi > pz !== zj > pz && px < ((xj - xi) * (pz - zi)) / (zj - zi + 1e-12) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}
