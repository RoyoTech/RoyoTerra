import * as THREE from "three";
import { WorldCollider } from "../physics/worldCollider";
import type { TextureBundle } from "../textures/procedural";
import type {
  BasemapMode,
  BarrierFeature,
  BuildingFeature,
  InspectPayload,
  ProvenanceLevel,
  SceneManifest,
  TerrainData,
  WorldData,
} from "../types";

export interface BuiltWorld {
  root: THREE.Group;
  terrainMesh: THREE.Mesh;
  apronMesh: THREE.Mesh;
  propsGroup: THREE.Group;
  buildingsGroup: THREE.Group;
  treesGroup: THREE.Group;
  fencesGroup: THREE.Group;
  inferredFencesGroup: THREE.Group;
  labelsGroup: THREE.Group;
  boundaryGroup: THREE.Group;
  roadsGroup: THREE.Group;
  areasGroup: THREE.Group;
  lampLights: THREE.MeshStandardMaterial[];
  pickables: THREE.Object3D[];
  setProvenanceMode: (enabled: boolean) => void;
  setBasemap: (mode: BasemapMode) => Promise<void>;
  setShowFences: (show: boolean, includeInferred: boolean) => void;
  dispose: () => void;
}

const PROV_COLORS: Record<ProvenanceLevel, number> = {
  real: 0x10b981,
  estimated: 0xf59e0b,
  inferred: 0xef4444,
};

function makeTextSprite(text: string, bg = "rgba(15,23,42,0.82)", fg = "#f8fafc"): THREE.Sprite {
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d")!;
  ctx.font = "600 26px Inter, Arial, sans-serif";
  const w = Math.max(110, Math.ceil(ctx.measureText(text).width + 32));
  const h = 48;
  canvas.width = w;
  canvas.height = h;
  ctx.font = "600 26px Inter, Arial, sans-serif";
  ctx.fillStyle = bg;
  roundRect(ctx, 2, 2, w - 4, h - 4, 10);
  ctx.fill();
  ctx.strokeStyle = "rgba(255,255,255,0.28)";
  ctx.lineWidth = 2;
  ctx.stroke();
  ctx.fillStyle = fg;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(text, w / 2, h / 2 + 1);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: true });
  const sprite = new THREE.Sprite(mat);
  const scaleH = 1.15;
  sprite.scale.set((scaleH * w) / h, scaleH, 1);
  sprite.renderOrder = 10;
  return sprite;
}

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + w - r, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx.lineTo(x + w, y + h - r);
  ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  ctx.lineTo(x + r, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - r);
  ctx.lineTo(x, y + r);
  ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.closePath();
}

function latLonToTile(lat: number, lon: number, z: number): [number, number] {
  const n = Math.pow(2, z);
  const x = Math.floor(((lon + 180) / 360) * n);
  const lr = (lat * Math.PI) / 180;
  const y = Math.floor(((1 - Math.asinh(Math.tan(lr)) / Math.PI) / 2) * n);
  return [x, y];
}

function tileBounds(x: number, y: number, z: number): [number, number, number, number] {
  const n = Math.pow(2, z);
  const w = (x / n) * 360 - 180;
  const e = ((x + 1) / n) * 360 - 180;
  const north = (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / n))) * 180) / Math.PI;
  const south = (Math.atan(Math.sinh(Math.PI * (1 - (2 * (y + 1)) / n))) * 180) / Math.PI;
  return [w, south, e, north];
}

/**
 * Fetches live Esri World Imagery tiles directly in the user's browser
 * (never cached into git or redistributed). Uses crisp native z=19 for core AOI
 * and z=16/17 for the wider surrounding city context apron.
 */
async function loadEsriBoxTexture(
  west: number,
  south: number,
  east: number,
  north: number,
  zoom: number,
  maxOutSize = 2048
): Promise<THREE.CanvasTexture | null> {
  let z = zoom;
  let [x0, y0] = latLonToTile(north, west, z);
  let [x1, y1] = latLonToTile(south, east, z);
  while ((Math.abs(x1 - x0) + 1) * (Math.abs(y1 - y0) + 1) > 81 && z > 15) {
    z--;
    [x0, y0] = latLonToTile(north, west, z);
    [x1, y1] = latLonToTile(south, east, z);
  }
  const txMin = Math.min(x0, x1);
  const txMax = Math.max(x0, x1);
  const tyMin = Math.min(y0, y1);
  const tyMax = Math.max(y0, y1);

  const tilesW = (txMax - txMin + 1) * 256;
  const tilesH = (tyMax - tyMin + 1) * 256;
  const canvas = document.createElement("canvas");
  canvas.width = tilesW;
  canvas.height = tilesH;
  const ctx = canvas.getContext("2d")!;

  let loadedCount = 0;
  const loads: Promise<void>[] = [];
  for (let ty = tyMin; ty <= tyMax; ty++) {
    for (let tx = txMin; tx <= txMax; tx++) {
      const url = `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${z}/${ty}/${tx}`;
      loads.push(
        new Promise((resolve) => {
          const img = new Image();
          img.crossOrigin = "anonymous";
          img.onload = () => {
            ctx.drawImage(img, (tx - txMin) * 256, (ty - tyMin) * 256);
            loadedCount++;
            resolve();
          };
          img.onerror = () => resolve();
          img.src = url;
        })
      );
    }
  }
  await Promise.all(loads);
  if (loadedCount === 0) return null;

  const [tw, , , tn] = tileBounds(txMin, tyMin, z);
  const [, ts, te] = tileBounds(txMax, tyMax, z);
  const my = (lat: number) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360));
  const myN = my(tn);
  const myS = my(ts);
  const sx = ((west - tw) / (te - tw)) * tilesW;
  const sw = ((east - west) / (te - tw)) * tilesW;
  const sy = ((myN - my(north)) / (myN - myS)) * tilesH;
  const sh = ((my(north) - my(south)) / (myN - myS)) * tilesH;

  const outW = Math.min(maxOutSize, Math.max(512, Math.round(sw)));
  const outH = Math.max(256, Math.round((outW * sh) / Math.max(1, sw)));
  const out = document.createElement("canvas");
  out.width = outW;
  out.height = outH;
  const octx = out.getContext("2d")!;
  octx.drawImage(canvas, sx, sy, sw, sh, 0, 0, outW, outH);

  const tex = new THREE.CanvasTexture(out);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.magFilter = THREE.LinearFilter;
  return tex;
}

/** Builds a clean extruded quad/strip ribbon along a polyline draped on terrain. */
function buildRoadRibbonGeometry(
  rawPts: [number, number, number][],
  halfW: number,
  yOffset: number,
  collider: WorldCollider,
  uvRepeatLen = 8
): THREE.BufferGeometry {
  const pts: [number, number, number][] = [];
  for (let i = 0; i < rawPts.length; i++) {
    const cur = rawPts[i];
    if (i > 0) {
      const prev = rawPts[i - 1];
      const d = Math.hypot(cur[0] - prev[0], cur[1] - prev[1]);
      const steps = Math.max(1, Math.ceil(d / 8.0));
      for (let s = 1; s < steps; s++) {
        const t = s / steps;
        pts.push([
          prev[0] + (cur[0] - prev[0]) * t,
          prev[1] + (cur[1] - prev[1]) * t,
          prev[2] + (cur[2] - prev[2]) * t,
        ]);
      }
    }
    pts.push(cur);
  }

  const positions: number[] = [];
  const uvs: number[] = [];
  const indices: number[] = [];
  let accLen = 0;

  for (let i = 0; i < pts.length; i++) {
    const [e, n] = pts[i];
    const x = e;
    const z = -n;
    if (i > 0) {
      accLen += Math.hypot(e - pts[i - 1][0], n - pts[i - 1][1]);
    }
    let dx = 0;
    let dz = 0;
    if (i < pts.length - 1) {
      dx += pts[i + 1][0] - e;
      dz += -(pts[i + 1][1] - n);
    }
    if (i > 0) {
      dx += e - pts[i - 1][0];
      dz += -(n - pts[i - 1][1]);
    }
    const ln = Math.hypot(dx, dz) || 1;
    const nx = -dz / ln;
    const nz = dx / ln;

    const lx = x + nx * halfW;
    const lz = z + nz * halfW;
    const rx = x - nx * halfW;
    const rz = z - nz * halfW;
    const ly = collider.sampleTerrainY(lx, lz) + yOffset;
    const ry = collider.sampleTerrainY(rx, rz) + yOffset;

    positions.push(lx, ly, lz, rx, ry, rz);
    const v = accLen / uvRepeatLen;
    uvs.push(0, v, 1, v);

    if (i > 0) {
      const base = (i - 1) * 2;
      indices.push(base, base + 2, base + 1, base + 1, base + 2, base + 3);
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute("uv", new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(indices);
  geo.computeVertexNormals();
  return geo;
}

/** Projects world (x, z) directly onto the AOI aerial orthophoto UV space [0..1]. */
function applyAerialPlanarUVs(geo: THREE.BufferGeometry, terrainW: number, terrainD: number) {
  const pos = geo.getAttribute("position");
  const uv = new Float32Array(pos.count * 2);
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const z = pos.getZ(i);
    uv[i * 2] = (x + terrainW * 0.5) / Math.max(1e-6, terrainW);
    uv[i * 2 + 1] = 1.0 - (z + terrainD * 0.5) / Math.max(1e-6, terrainD);
  }
  geo.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
}

interface RoofMatRecord {
  mat: THREE.MeshStandardMaterial;
  baseColor: number;
  baseMap: THREE.Texture | null;
  prov: ProvenanceLevel;
  geo: THREE.BufferGeometry;
  baseUv: THREE.BufferAttribute;
  aerialUv: THREE.BufferAttribute;
}

/** Builds clean meter-scaled side-wall + aerial-projectable roof geometry. */
function buildBuildingMeshes(
  b: BuildingFeature,
  tex: TextureBundle,
  terrain: TerrainData,
  isEuropean: boolean
): {
  group: THREE.Group;
  wallMat: THREE.MeshStandardMaterial;
  roofRecord: RoofMatRecord;
} {
  const group = new THREE.Group();
  const baseY = b.base_y - b.skirt_m;
  const wallH = b.height_m + b.skirt_m;
  const pts: [number, number][] = b.polygon.map(([e, n]) => [e, -n]);

  // Wall geometry with crisp meter-scaled UVs
  const wPos: number[] = [];
  const wUv: number[] = [];
  const wIdx: number[] = [];
  const tileW = b.type === "commercial" || b.type === "retail" ? 12.0 : 10.5;
  const tileH = b.type === "apartments" || isEuropean ? 9.5 : 6.4;

  let vCursor = 0;
  for (let i = 0; i < pts.length; i++) {
    const [ax, az] = pts[i];
    const [bx, bz] = pts[(i + 1) % pts.length];
    const segLen = Math.hypot(bx - ax, bz - az);
    if (segLen < 0.05) continue;
    const uMax = Math.max(0.25, segLen / tileW);
    const vMax = Math.max(0.45, b.height_m / tileH);

    wPos.push(ax, baseY, az, bx, baseY, bz, bx, baseY + wallH, bz, ax, baseY + wallH, az);
    wUv.push(0, 0, uMax, 0, uMax, vMax, 0, vMax);
    wIdx.push(vCursor, vCursor + 1, vCursor + 2, vCursor, vCursor + 2, vCursor + 3);
    vCursor += 4;
  }

  const wallGeo = new THREE.BufferGeometry();
  wallGeo.setAttribute("position", new THREE.Float32BufferAttribute(wPos, 3));
  wallGeo.setAttribute("uv", new THREE.Float32BufferAttribute(wUv, 2));
  wallGeo.setIndex(wIdx);
  wallGeo.computeVertexNormals();

  const wallTex =
    b.type === "commercial" || b.type === "retail"
      ? tex.wallFacadeCommercial
      : isEuropean && b.height_m >= 8
      ? tex.wallFacadeEuropean
      : tex.wallFacadeHouse;

  const wallColor = new THREE.Color(b.wall_color || "#e5dfd3");
  const wallMat = new THREE.MeshStandardMaterial({
    map: wallTex,
    color: wallColor,
    roughness: 0.85,
    metalness: 0.03,
    side: THREE.DoubleSide,
  });
  const wallMesh = new THREE.Mesh(wallGeo, wallMat);
  wallMesh.castShadow = true;
  wallMesh.receiveShadow = true;
  group.add(wallMesh);

  // Roof cap — clean crisp slab so real aerial roof photography projects WITHOUT distortion!
  const shape = new THREE.Shape();
  pts.forEach(([x, z], i) => {
    if (i === 0) shape.moveTo(x, -z);
    else shape.lineTo(x, -z);
  });
  shape.closePath();

  const topY = b.base_y + b.height_m;
  const roofColor = new THREE.Color(b.roof_color || "#6e625b");
  const roofTex =
    b.roof_shape === "mansard"
      ? tex.roofSlate
      : b.roof_shape === "hip" || b.roof_shape === "gable"
      ? isEuropean
        ? tex.roofSlate
        : tex.roofTile
      : tex.roofMetal;

  const roofGeo = new THREE.ExtrudeGeometry(shape, {
    depth: b.roof_shape === "mansard" ? 1.4 : 0.28,
    bevelEnabled: b.roof_shape !== "flat",
    bevelThickness: b.roof_shape === "mansard" ? 0.25 : 0.45,
    bevelSize: b.roof_shape === "mansard" ? 0.4 : 0.14,
    bevelSegments: 1,
  });
  roofGeo.rotateX(-Math.PI / 2);
  roofGeo.translate(0, topY, 0);

  // Store BOTH procedural meter-scaled UVs AND world-space aerial orthophoto UVs!
  const rp = roofGeo.getAttribute("position");
  const baseUvArr = new Float32Array(rp.count * 2);
  const aerialUvArr = new Float32Array(rp.count * 2);
  for (let i = 0; i < rp.count; i++) {
    const x = rp.getX(i);
    const z = rp.getZ(i);
    baseUvArr[i * 2] = x / 4.5;
    baseUvArr[i * 2 + 1] = z / 4.5;
    aerialUvArr[i * 2] = (x + terrain.width_m * 0.5) / Math.max(1e-6, terrain.width_m);
    aerialUvArr[i * 2 + 1] = 1.0 - (z + terrain.depth_m * 0.5) / Math.max(1e-6, terrain.depth_m);
  }
  const baseUv = new THREE.BufferAttribute(baseUvArr, 2);
  const aerialUv = new THREE.BufferAttribute(aerialUvArr, 2);
  roofGeo.setAttribute("uv", baseUv);

  const roofMat = new THREE.MeshStandardMaterial({
    map: roofTex,
    color: roofColor,
    roughness: 0.82,
    metalness: 0.06,
    side: THREE.DoubleSide,
  });
  const rMesh = new THREE.Mesh(roofGeo, roofMat);
  rMesh.castShadow = true;
  rMesh.receiveShadow = true;
  group.add(rMesh);

  return {
    group,
    wallMat,
    roofRecord: {
      mat: roofMat,
      baseColor: roofColor.getHex(),
      baseMap: roofTex,
      prov: b.roof_provenance,
      geo: roofGeo,
      baseUv,
      aerialUv,
    },
  };
}

function buildBarrierMesh(
  br: BarrierFeature,
  tex: TextureBundle
): { group: THREE.Group; mat: THREE.MeshStandardMaterial } {
  const group = new THREE.Group();
  const isWall = br.kind === "wall";
  const isHedge = br.kind === "hedge";

  const mat = isWall
    ? new THREE.MeshStandardMaterial({
        map: tex.masonryWall,
        color: 0xd9d2c5,
        roughness: 0.9,
        metalness: 0.02,
      })
    : isHedge
    ? new THREE.MeshStandardMaterial({
        map: tex.grass,
        color: 0x456e3a,
        roughness: 0.95,
      })
    : new THREE.MeshStandardMaterial({
        map: tex.fenceAlpha,
        color: 0xffffff,
        alphaTest: 0.42,
        transparent: true,
        side: THREE.DoubleSide,
        roughness: 0.48,
        metalness: 0.65,
      });

  const thick = isWall ? 0.22 : isHedge ? 0.55 : 0.06;
  const h = br.height_m;

  for (let i = 0; i < br.points.length - 1; i++) {
    const [e0, n0, y0] = br.points[i];
    const [e1, n1, y1] = br.points[i + 1];
    const dx = e1 - e0;
    const dz = -(n1 - n0);
    const len = Math.hypot(dx, dz);
    if (len < 0.25) continue;

    let geo: THREE.BufferGeometry;
    if (isWall || isHedge) {
      geo = new THREE.BoxGeometry(len, h, thick);
      const uv = geo.getAttribute("uv");
      for (let k = 0; k < uv.count; k++) {
        uv.setX(k, uv.getX(k) * Math.max(1, len / 2.2));
      }
    } else {
      geo = new THREE.PlaneGeometry(len, h);
      const uv = geo.getAttribute("uv");
      for (let k = 0; k < uv.count; k++) {
        uv.setX(k, uv.getX(k) * Math.max(1, len / 1.8));
      }
    }

    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.set((e0 + e1) * 0.5, (y0 + y1) * 0.5 + h * 0.5, -(n0 + n1) * 0.5);
    mesh.rotation.y = -Math.atan2(dz, dx);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    group.add(mesh);

    if (!isWall && !isHedge) {
      const postGeo = new THREE.BoxGeometry(0.11, h + 0.08, 0.11);
      const postMat = new THREE.MeshStandardMaterial({ color: 0x2a3138, metalness: 0.6, roughness: 0.45 });
      for (const [pe, pn, py] of [
        [e0, n0, y0],
        [e1, n1, y1],
      ]) {
        const post = new THREE.Mesh(postGeo, postMat);
        post.position.set(pe, py + (h + 0.08) * 0.5, -pn);
        post.castShadow = true;
        group.add(post);
      }
    }
  }

  return { group, mat };
}

function buildSkyDome(): THREE.Mesh {
  const geo = new THREE.SphereGeometry(1400, 24, 16);
  const mat = new THREE.ShaderMaterial({
    side: THREE.BackSide,
    depthWrite: false,
    uniforms: {
      topColor: { value: new THREE.Color(0x3f7ec2) },
      bottomColor: { value: new THREE.Color(0xdcebf7) },
    },
    vertexShader: `
      varying vec3 vWorldPosition;
      void main() {
        vec4 wp = modelMatrix * vec4(position, 1.0);
        vWorldPosition = wp.xyz;
        gl_Position = projectionMatrix * viewMatrix * wp;
      }
    `,
    fragmentShader: `
      uniform vec3 topColor;
      uniform vec3 bottomColor;
      varying vec3 vWorldPosition;
      void main() {
        float h = clamp(normalize(vWorldPosition).y * 1.4, 0.0, 1.0);
        gl_FragColor = vec4(mix(bottomColor, topColor, pow(h, 0.55)), 1.0);
      }
    `,
  });
  return new THREE.Mesh(geo, mat);
}

export function buildWorld(
  manifest: SceneManifest,
  terrain: TerrainData,
  world: WorldData,
  collider: WorldCollider,
  tex: TextureBundle
): BuiltWorld {
  const root = new THREE.Group();
  const pickables: THREE.Object3D[] = [];
  const origMaterials: { mat: THREE.MeshStandardMaterial; color: number; prov: ProvenanceLevel; map: THREE.Texture | null }[] = [];
  const roofRecords: RoofMatRecord[] = [];
  const trackMat = (mat: THREE.MeshStandardMaterial, prov: ProvenanceLevel) => {
    origMaterials.push({ mat, color: mat.color.getHex(), prov, map: mat.map });
  };
  const registerInspect = (obj: THREE.Object3D, payload: InspectPayload) => {
    obj.userData.inspect = payload;
    pickables.push(obj);
  };

  let provenanceActive = false;
  let activeBasemap: BasemapMode = "vector";

  const isEuropean =
    manifest.architectural_profile === "european_classic" ||
    ["FR", "ES", "IT", "DE", "PT", "GB"].includes((manifest.country_code || "").toUpperCase());

  // 0. Smooth gradient sky dome
  root.add(buildSkyDome());

  // 1. Core terrain mesh (exact DEM + aerial UVs)
  const tGeo = new THREE.PlaneGeometry(terrain.width_m, terrain.depth_m, terrain.cols - 1, terrain.rows - 1);
  tGeo.rotateX(-Math.PI / 2);
  const tPos = tGeo.getAttribute("position");
  for (let r = 0; r < terrain.rows; r++) {
    for (let c = 0; c < terrain.cols; c++) {
      tPos.setY(r * terrain.cols + c, terrain.heights[r][c]);
    }
  }
  tGeo.computeVertexNormals();
  applyAerialPlanarUVs(tGeo, terrain.width_m, terrain.depth_m);

  const vectorGroundMat = new THREE.MeshStandardMaterial({
    color: 0xa2a89a,
    roughness: 0.96,
    metalness: 0.0,
  });
  const terrainMesh = new THREE.Mesh(tGeo, vectorGroundMat);
  terrainMesh.receiveShadow = true;
  root.add(terrainMesh);

  // Wider surrounding city context apron (3.8× AOI draped with real Esri z=17 imagery!)
  const apronScale = 4.2;
  const apronGeo = new THREE.PlaneGeometry(terrain.width_m * apronScale, terrain.depth_m * apronScale);
  apronGeo.rotateX(-Math.PI / 2);
  const apronMat = new THREE.MeshStandardMaterial({ color: 0x8f9688, roughness: 1.0 });
  const apron = new THREE.Mesh(apronGeo, apronMat);
  apron.position.y = -0.35;
  root.add(apron);

  // 2. Areas (parks, grass, pools) — hidden in satellite mode so real imagery shows cleanly!
  const areasGroup = new THREE.Group();
  for (const a of world.areas) {
    if (a.polygon.length < 3) continue;
    const shape = new THREE.Shape();
    a.polygon.forEach(([e, n], i) => {
      if (i === 0) shape.moveTo(e, n);
      else shape.lineTo(e, n);
    });
    shape.closePath();
    const g = new THREE.ShapeGeometry(shape);
    g.rotateX(-Math.PI / 2);
    const isWater = a.kind === "swimming_pool";
    const isParking = a.kind === "parking";
    const mat = new THREE.MeshStandardMaterial({
      map: isWater ? tex.water : isParking ? tex.asphalt : tex.grass,
      color: isWater ? 0xffffff : isParking ? 0x565a61 : 0x7ba159,
      roughness: isWater ? 0.18 : 0.94,
      side: THREE.DoubleSide,
    });
    const m = new THREE.Mesh(g, mat);
    m.position.y = a.ground_y + (isWater ? 0.11 : 0.09);
    m.receiveShadow = true;
    areasGroup.add(m);
  }
  root.add(areasGroup);

  // 3. Vector roads & raised sidewalks (hidden in Esri satellite mode so real streets/cars/crosswalks shine!)
  const roadsGroup = new THREE.Group();
  const roadMat = new THREE.MeshStandardMaterial({
    map: tex.asphalt,
    color: 0xffffff,
    roughness: 0.9,
    metalness: 0.02,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2,
  });
  const sidewalkMat = new THREE.MeshStandardMaterial({
    map: tex.sidewalk,
    color: 0xe6e3dc,
    roughness: 0.92,
    polygonOffset: true,
    polygonOffsetFactor: -1,
    polygonOffsetUnits: -1,
  });
  const stripeMat = new THREE.MeshStandardMaterial({
    color: 0xf1f5f9,
    roughness: 0.72,
    polygonOffset: true,
    polygonOffsetFactor: -4,
    polygonOffsetUnits: -4,
  });

  const labelPlaced = new Map<string, [number, number]>();
  for (const r of world.roads) {
    if (r.points.length < 2) continue;
    const isMinorPath = r.highway === "footway" || r.highway === "path" || r.highway === "steps";
    if (!isMinorPath && r.sidewalk_width_m > 0.2) {
      const swGeo = buildRoadRibbonGeometry(
        r.points,
        r.width_m * 0.5 + r.sidewalk_width_m,
        0.18,
        collider,
        6
      );
      const swMesh = new THREE.Mesh(swGeo, sidewalkMat);
      swMesh.receiveShadow = true;
      roadsGroup.add(swMesh);
    }

    const rGeo = buildRoadRibbonGeometry(
      r.points,
      r.width_m * 0.5,
      isMinorPath ? 0.2 : 0.25,
      collider,
      7
    );
    const rMesh = new THREE.Mesh(rGeo, isMinorPath ? sidewalkMat : roadMat);
    rMesh.receiveShadow = true;
    roadsGroup.add(rMesh);

    if (!isMinorPath && r.width_m >= 7.2) {
      for (let i = 0; i < r.points.length - 1; i++) {
        const [e0, n0] = r.points[i];
        const [e1, n1] = r.points[i + 1];
        const segLen = Math.hypot(e1 - e0, n1 - n0);
        const dashes = Math.floor(segLen / 6.5);
        const ang = Math.atan2(-(n1 - n0), e1 - e0);
        for (let d = 0; d < dashes; d++) {
          const t = (d + 0.5) / dashes;
          const de = e0 + (e1 - e0) * t;
          const dn = n0 + (n1 - n0) * t;
          const dm = new THREE.Mesh(new THREE.PlaneGeometry(2.6, 0.16), stripeMat);
          dm.rotation.x = -Math.PI / 2;
          dm.rotation.z = -ang;
          dm.position.set(de, collider.sampleTerrainY(de, -dn) + 0.29, -dn);
          roadsGroup.add(dm);
        }
      }
    }

    if (r.name && !labelPlaced.has(r.name) && r.points.length >= 2) {
      const mid = r.points[Math.floor(r.points.length / 2)];
      labelPlaced.set(r.name, [mid[0], mid[1]]);
    }
  }
  root.add(roadsGroup);

  // 4. Buildings (aerial roof texture ready!)
  const buildingsGroup = new THREE.Group();
  for (const b of world.buildings) {
    const built = buildBuildingMeshes(b, tex, terrain, isEuropean);
    trackMat(built.wallMat, b.provenance);
    roofRecords.push(built.roofRecord);
    const payload: InspectPayload = {
      title: b.name || `${b.type.replace(/_/g, " ")} (${b.levels} fl)`,
      provenance: b.provenance,
      fields: [
        ["Height", `${b.height_m.toFixed(1)} m (${b.height_source})`],
        ["Levels", `${b.levels}`],
        ["Area", `${b.area_m2.toFixed(0)} m²`],
        ["Roof", `${b.roof_shape} (${b.roof_provenance})`],
        ["Footprint", b.footprint_source],
        ["ID", b.id],
      ],
    };
    built.group.traverse((child) => {
      if ((child as THREE.Mesh).isMesh) registerInspect(child, payload);
    });
    buildingsGroup.add(built.group);
  }
  root.add(buildingsGroup);

  // 5. Fences — separate REAL OSM barriers from INFERRED front fences!
  const fencesGroup = new THREE.Group();
  const inferredFencesGroup = new THREE.Group();
  for (const br of world.barriers) {
    const built = buildBarrierMesh(br, tex);
    trackMat(built.mat, br.provenance);
    const payload: InspectPayload = {
      title: br.kind === "wall" ? "Perimeter Wall" : br.kind === "hedge" ? "Hedge" : "Fence / Reja",
      provenance: br.provenance,
      fields: [
        ["Height", `${br.height_m.toFixed(2)} m`],
        ["Source", br.source],
        ["Type", br.kind],
      ],
    };
    built.group.traverse((child) => {
      if ((child as THREE.Mesh).isMesh) registerInspect(child, payload);
    });
    if (br.provenance === "real") fencesGroup.add(built.group);
    else inferredFencesGroup.add(built.group);
  }
  inferredFencesGroup.visible = false; // clean default: never clutter real imagery with guessed bars
  root.add(fencesGroup);
  root.add(inferredFencesGroup);

  // 6. Natural multi-cluster trees (real Meta/WRI CHMv2 heights!)
  const treesGroup = new THREE.Group();
  const trunkMat = new THREE.MeshStandardMaterial({ color: 0x5d4534, roughness: 0.96 });
  const leafPalette = [0x3b6332, 0x4b743a, 0x32582e, 0x5a7e3e, 0x446837];
  const leafMats = leafPalette.map(
    (col) => new THREE.MeshStandardMaterial({ color: col, roughness: 0.9, flatShading: true })
  );
  leafMats.forEach((m) => trackMat(m, "estimated"));

  const clusterGeo = new THREE.IcosahedronGeometry(1.0, 1);
  for (const t of world.trees) {
    const tg = new THREE.Group();
    const h = t.height_m;
    const trunkH = h * 0.42;
    const trunk = new THREE.Mesh(
      new THREE.CylinderGeometry(t.trunk_radius_m * 0.55, t.trunk_radius_m * 1.1, trunkH, 7),
      trunkMat
    );
    trunk.position.y = trunkH * 0.5;
    trunk.castShadow = true;
    tg.add(trunk);

    const cr = t.crown_radius_m * 0.88;
    const lm = leafMats[t.variant % leafMats.length];
    const lmAlt = leafMats[(t.variant + 2) % leafMats.length];
    // 5-puff asymmetric canopy silhouette reads organically from both aerial and street level
    const puffs: [number, number, number, number, number, THREE.MeshStandardMaterial][] = [
      [0, trunkH + (h - trunkH) * 0.48, 0, cr * 0.92, (h - trunkH) * 0.45, lm],
      [cr * 0.45, trunkH + (h - trunkH) * 0.3, cr * 0.18, cr * 0.62, cr * 0.52, lmAlt],
      [-cr * 0.42, trunkH + (h - trunkH) * 0.28, -cr * 0.22, cr * 0.58, cr * 0.48, lm],
      [cr * 0.12, trunkH + (h - trunkH) * 0.32, -cr * 0.46, cr * 0.54, cr * 0.46, lmAlt],
      [-cr * 0.16, trunkH + (h - trunkH) * 0.65, cr * 0.2, cr * 0.55, cr * 0.45, lmAlt],
    ];
    for (const [px, py, pz, sx, sy, mat] of puffs) {
      const puff = new THREE.Mesh(clusterGeo, mat);
      puff.position.set(px, py, pz);
      puff.scale.set(sx, sy, sx);
      puff.castShadow = true;
      puff.receiveShadow = true;
      tg.add(puff);
    }

    tg.position.set(t.east, t.ground_y, -t.north);
    const payload: InspectPayload = {
      title: t.species ? `Tree (${t.species})` : "Urban Tree",
      provenance: t.provenance,
      fields: [
        ["Height", `${t.height_m.toFixed(1)} m`],
        ["Crown Radius", `${t.crown_radius_m.toFixed(1)} m`],
        ["Source", t.source],
      ],
    };
    tg.traverse((ch) => {
      if ((ch as THREE.Mesh).isMesh) registerInspect(ch, payload);
    });
    treesGroup.add(tg);
  }
  root.add(treesGroup);

  // 7. Street furniture (bus stops, signals, stop signs, lamps)
  const propsGroup = new THREE.Group();
  const poleMat = new THREE.MeshStandardMaterial({ color: 0x3b424c, metalness: 0.72, roughness: 0.4 });
  const lampLights: THREE.MeshStandardMaterial[] = [];
  const lampHeadMat = new THREE.MeshStandardMaterial({
    color: 0xfef3c7,
    emissive: 0xfcd34d,
    emissiveIntensity: 0.0,
    roughness: 0.3,
  });
  lampLights.push(lampHeadMat);

  for (const p of world.props) {
    const px = p.east;
    const pz = -p.north;
    const py = collider.sampleWalkableY(px, pz);
    if (p.kind === "street_lamp") {
      const lg = new THREE.Group();
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.09, 6.0, 6), poleMat);
      pole.position.y = 3.0;
      lg.add(pole);
      const arm = new THREE.Mesh(new THREE.BoxGeometry(1.0, 0.08, 0.08), poleMat);
      arm.position.set(0.45, 5.9, 0);
      lg.add(arm);
      const head = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.12, 0.24), lampHeadMat);
      head.position.set(0.92, 5.82, 0);
      lg.add(head);
      lg.rotation.y = p.heading_rad ?? 0;
      lg.position.set(px, py, pz);
      propsGroup.add(lg);
    } else if (p.kind === "bus_stop") {
      const bg = new THREE.Group();
      const accent = manifest.country_code === "CL" ? 0xdc2626 : 0x0284c7;
      const roof = new THREE.Mesh(
        new THREE.BoxGeometry(3.4, 0.14, 1.4),
        new THREE.MeshStandardMaterial({ color: accent, roughness: 0.4, metalness: 0.3 })
      );
      roof.position.y = 2.45;
      roof.castShadow = true;
      bg.add(roof);
      const glass = new THREE.Mesh(
        new THREE.BoxGeometry(3.2, 2.1, 0.08),
        new THREE.MeshStandardMaterial({ color: 0x93c5fd, transparent: true, opacity: 0.42 })
      );
      glass.position.set(0, 1.2, -0.58);
      bg.add(glass);
      bg.position.set(px, py, pz);
      registerInspect(roof, {
        title: p.name || "Bus Stop",
        provenance: "real",
        fields: [["Kind", "bus_stop"], ["Source", "openstreetmap"]],
      });
      propsGroup.add(bg);
    } else if (p.kind === "traffic_signals") {
      const tg = new THREE.Group();
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.11, 5.2, 7), poleMat);
      pole.position.y = 2.6;
      tg.add(pole);
      const box = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.95, 0.32), new THREE.MeshStandardMaterial({ color: 0x181c20 }));
      box.position.y = 4.6;
      tg.add(box);
      [0xef4444, 0xf59e0b, 0x22c55e].forEach((col, i) => {
        const bulb = new THREE.Mesh(new THREE.CircleGeometry(0.09, 10), new THREE.MeshBasicMaterial({ color: col }));
        bulb.position.set(0, 4.9 - i * 0.28, 0.17);
        tg.add(bulb);
      });
      tg.position.set(px, py, pz);
      propsGroup.add(tg);
    }
  }
  root.add(propsGroup);

  // 8. Street name signs
  const labelsGroup = new THREE.Group();
  for (const [name, [e, n]] of labelPlaced.entries()) {
    const sp = makeTextSprite(name);
    sp.position.set(e, collider.sampleTerrainY(e, -n) + 8.5, -n);
    labelsGroup.add(sp);
  }
  root.add(labelsGroup);

  // 9. Focus Lab 4-block perimeter highlight
  const boundaryGroup = new THREE.Group();
  if (manifest.focus_corners_local && manifest.focus_corners_local.length >= 3) {
    const ring = [...manifest.focus_corners_local, manifest.focus_corners_local[0]];
    const bPts = ring.map(([e, n]) => new THREE.Vector3(e, collider.sampleTerrainY(e, -n) + 0.55, -n));
    const lineGeo = new THREE.BufferGeometry().setFromPoints(bPts);
    const lineMat = new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.92 });
    boundaryGroup.add(new THREE.Line(lineGeo, lineMat));
  }
  root.add(boundaryGroup);

  const cachedTextures: Record<string, THREE.Texture> = {};

  function applyRoofTexture(aerialTex: THREE.Texture | null) {
    for (const rec of roofRecords) {
      if (provenanceActive) {
        rec.mat.map = null;
        rec.mat.color.setHex(PROV_COLORS[rec.prov]);
      } else if (aerialTex) {
        rec.geo.setAttribute("uv", rec.aerialUv);
        rec.mat.map = aerialTex;
        rec.mat.color.setHex(0xffffff);
        rec.mat.roughness = 0.88;
        rec.mat.metalness = 0.04;
      } else {
        rec.geo.setAttribute("uv", rec.baseUv);
        rec.mat.map = rec.baseMap;
        rec.mat.color.setHex(rec.baseColor);
      }
      rec.mat.needsUpdate = true;
    }
  }

  const setProvenanceMode = (enabled: boolean) => {
    provenanceActive = enabled;
    for (const entry of origMaterials) {
      if (enabled) {
        entry.mat.map = null;
        entry.mat.color.setHex(PROV_COLORS[entry.prov]);
      } else {
        entry.mat.map = entry.map;
        entry.mat.color.setHex(entry.color);
      }
      entry.mat.needsUpdate = true;
    }
    const useAerialOnRoof = !enabled && activeBasemap === "esri" && Boolean(cachedTextures.esri);
    applyRoofTexture(useAerialOnRoof ? cachedTextures.esri : null);
    if (enabled) {
      roadsGroup.visible = true;
      areasGroup.visible = true;
    } else if (activeBasemap === "esri") {
      roadsGroup.visible = false;
      areasGroup.visible = false;
    }
  };

  const setBasemap = async (mode: BasemapMode) => {
    activeBasemap = mode;
    if (mode === "vector") {
      terrainMesh.material = vectorGroundMat;
      roadsGroup.visible = true;
      areasGroup.visible = true;
      apron.visible = true;
      apronMat.map = null;
      apronMat.color.setHex(0x828c7d);
      apronMat.needsUpdate = true;
      applyRoofTexture(null);
      return;
    }
    if (mode === "eox" && manifest.aerial?.available && manifest.aerial.file) {
      if (!cachedTextures.eox) {
        const t = await new THREE.TextureLoader().loadAsync(`./scenes/${manifest.id}/${manifest.aerial.file}`);
        t.colorSpace = THREE.SRGBColorSpace;
        cachedTextures.eox = t;
      }
      terrainMesh.material = new THREE.MeshStandardMaterial({ map: cachedTextures.eox, roughness: 0.96 });
      roadsGroup.visible = true;
      areasGroup.visible = true;
      applyRoofTexture(cachedTextures.eox);
      return;
    }
    if (mode === "esri") {
      const { west, south, east, north } = manifest.bbox;
      if (!cachedTextures.esri) {
        const t = await loadEsriBoxTexture(west, south, east, north, 19, 2048);
        if (t) cachedTextures.esri = t;
      }
      if (!cachedTextures.esriApron) {
        const dw = (east - west) * ((apronScale - 1) * 0.5);
        const dh = (north - south) * ((apronScale - 1) * 0.5);
        loadEsriBoxTexture(west - dw, south - dh, east + dw, north + dh, 17, 1024).then((at) => {
          if (at) {
            cachedTextures.esriApron = at;
            apronMat.map = at;
            apronMat.color.setHex(0xffffff);
            apronMat.needsUpdate = true;
          }
        });
      }
      if (cachedTextures.esri) {
        terrainMesh.material = new THREE.MeshStandardMaterial({
          map: cachedTextures.esri,
          roughness: 0.96,
          metalness: 0.0,
        });
        roadsGroup.visible = false; // Real satellite streets, crosswalks, curbs & cars shine through!
        areasGroup.visible = false; // Real satellite parks, yards & pools shine through!
        applyRoofTexture(provenanceActive ? null : cachedTextures.esri);
      } else {
        // Fallback gracefully to cached EOX Sentinel-2 if Esri blocked/offline
        await setBasemap("eox");
      }
    }
  };

  const setShowFences = (show: boolean, includeInferred: boolean) => {
    fencesGroup.visible = show;
    inferredFencesGroup.visible = show && includeInferred;
  };

  return {
    root,
    terrainMesh,
    apronMesh: apron,
    propsGroup,
    buildingsGroup,
    treesGroup,
    fencesGroup,
    inferredFencesGroup,
    labelsGroup,
    boundaryGroup,
    roadsGroup,
    areasGroup,
    lampLights,
    pickables,
    setProvenanceMode,
    setBasemap,
    setShowFences,
    dispose: () => {
      root.traverse((obj) => {
        const m = obj as THREE.Mesh;
        if (m.geometry) m.geometry.dispose();
        if (m.material) {
          const mats = Array.isArray(m.material) ? m.material : [m.material];
          mats.forEach((mm) => mm.dispose());
        }
      });
      Object.values(cachedTextures).forEach((t) => t.dispose());
    },
  };
}
