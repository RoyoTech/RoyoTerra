import "./styles.css";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { WorldCollider } from "./physics/worldCollider";
import { computeSunDirection } from "./scene/solar";
import { createGoogle3DTilesLayer, type Google3DTilesHandle } from "./scene/google3dTiles";
import { buildWorld, type BuiltWorld } from "./scene/worldBuilder";
import { createProceduralTextures } from "./textures/procedural";
import type {
  BasemapMode,
  InspectPayload,
  NavMode,
  SceneIndexEntry,
  SceneManifest,
  TerrainData,
  WorldData,
} from "./types";

const EYE_HEIGHT = 1.68;
const PLAYER_RADIUS = 0.42;
const GRAVITY = 20.0;
const JUMP_SPEED = 7.0;

declare global {
  interface Window {
    __royoterra?: {
      getState: () => Record<string, unknown>;
      setMode: (mode: NavMode) => void;
      setCameraPose: (x: number, y: number, z: number, yawDeg: number, pitchDeg: number) => void;
      setOrbitPose: (pos: [number, number, number], target: [number, number, number]) => void;
      setProvenance: (enabled: boolean) => void;
      setBasemap: (mode: BasemapMode) => Promise<void>;
      loadScene: (id: string) => Promise<void>;
      setTimeHour: (h: number) => void;
      stepWalk: (forward: number, right: number, dt: number, steps: number) => {
        moved: number;
        hitAny: boolean;
        pos: [number, number, number];
      };
      getCollisionCounts: () => Record<string, number>;
      getGoogleTilesDebug: () => Record<string, unknown> | null;
    };
  }
}

const canvas = document.getElementById("scene-canvas") as HTMLCanvasElement;
const minimapCanvas = document.getElementById("minimap") as HTMLCanvasElement;
const minimapCtx = minimapCanvas.getContext("2d")!;

const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.08;

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x9ec5eb);
scene.fog = new THREE.FogExp2(0xc4dcf2, 0.0018);

const camera = new THREE.PerspectiveCamera(62, window.innerWidth / window.innerHeight, 0.15, 2200);
const orbitControls = new OrbitControls(camera, canvas);
orbitControls.enableDamping = true;
orbitControls.dampingFactor = 0.08;
orbitControls.maxPolarAngle = Math.PI * 0.49;
orbitControls.minDistance = 8;
orbitControls.maxDistance = 680;
orbitControls.enabled = false;

// Lights
const hemiLight = new THREE.HemisphereLight(0xd9ecff, 0x6b675c, 0.78);
scene.add(hemiLight);

const sunLight = new THREE.DirectionalLight(0xfff4df, 2.15);
sunLight.castShadow = true;
sunLight.shadow.mapSize.set(2048, 2048);
sunLight.shadow.camera.near = 10;
sunLight.shadow.camera.far = 700;
const shadowBound = 210;
sunLight.shadow.camera.left = -shadowBound;
sunLight.shadow.camera.right = shadowBound;
sunLight.shadow.camera.top = shadowBound;
sunLight.shadow.camera.bottom = -shadowBound;
sunLight.shadow.bias = -0.0005;
scene.add(sunLight);

const textures = createProceduralTextures();
const raycaster = new THREE.Raycaster();

let activeManifest: SceneManifest | null = null;
let activeWorldData: WorldData | null = null;
let activeCollider: WorldCollider | null = null;
let builtWorld: BuiltWorld | null = null;
let googleTiles: Google3DTilesHandle | null = null;
let navMode: NavMode = "walk";

const GMAPS_STORAGE_KEY = "royoterra_gmaps_key";

// Player state (walk / fly)
const playerPos = new THREE.Vector3(0, EYE_HEIGHT, 0);
let yaw = 0; // radians, 0 = looking -Z (North)
let pitch = 0;
let velY = 0;
let grounded = true;

const keys = new Set<string>();
let isDragging = false;
let lastMouseX = 0;
let lastMouseY = 0;
let dragDist = 0;
let fpsFrames = 0;
let fpsTimer = performance.now();
let currentFps = 0;

// UI refs
const loadingOverlay = document.getElementById("loading-overlay")!;
const loadingStatus = document.getElementById("loading-status")!;
const sceneSubtitle = document.getElementById("scene-subtitle")!;
const sceneSelect = document.getElementById("scene-select") as HTMLSelectElement;
const controlPanel = document.getElementById("control-panel")!;
const timeSlider = document.getElementById("time-slider") as HTMLInputElement;
const timeLabel = document.getElementById("time-label")!;
const basemapSelect = document.getElementById("basemap-select") as HTMLSelectElement;
const chkProvenance = document.getElementById("chk-provenance") as HTMLInputElement;
const chkTrees = document.getElementById("chk-trees") as HTMLInputElement;
const chkFences = document.getElementById("chk-fences") as HTMLInputElement;
const chkLabels = document.getElementById("chk-labels") as HTMLInputElement;
const chkBoundary = document.getElementById("chk-boundary") as HTMLInputElement;
const chkShadows = document.getElementById("chk-shadows") as HTMLInputElement;
const provLegend = document.getElementById("provenance-legend")!;
const statsEl = document.getElementById("scene-stats")!;
const sourcesEl = document.getElementById("sources-list")!;
const attrBar = document.getElementById("attribution-bar")!;
const hudMode = document.getElementById("hud-mode")!;
const hudFps = document.getElementById("hud-fps")!;
const btnGlb = document.getElementById("btn-download-glb") as HTMLAnchorElement;
const inspCard = document.getElementById("inspector-card")!;
const inspBadge = document.getElementById("insp-badge")!;
const inspTitle = document.getElementById("insp-title")!;
const inspBody = document.getElementById("insp-body")!;
const gmapsKeyInput = document.getElementById("gmaps-key-input") as HTMLInputElement;
const btnLoadTiles = document.getElementById("btn-load-3dtiles") as HTMLButtonElement;
const btnClearTiles = document.getElementById("btn-clear-3dtiles") as HTMLButtonElement;
const tilesStatusEl = document.getElementById("tiles-status")!;
const tilesOffsetRow = document.getElementById("tiles-offset-row")!;
const tilesOffsetSlider = document.getElementById("tiles-offset-slider") as HTMLInputElement;
const tilesOffsetLabel = document.getElementById("tiles-offset-label")!;

function setOpenLayerVisibilityFor3DTiles(active: boolean) {
  if (!builtWorld) return;
  builtWorld.terrainMesh.visible = !active;
  builtWorld.apronMesh.visible = !active;
  builtWorld.propsGroup.visible = !active;
  builtWorld.buildingsGroup.visible = !active;
  builtWorld.treesGroup.visible = !active && chkTrees.checked;
  builtWorld.roadsGroup.visible = !active && basemapSelect.value !== "esri";
  builtWorld.areasGroup.visible = !active && basemapSelect.value !== "esri";
  builtWorld.setShowFences(!active, chkFences.checked);
}

function updateAttributionBar() {
  if (!activeManifest) return;
  if (googleTiles) {
    attrBar.textContent = `${googleTiles.getAttributionText()} · Overlays: © OpenStreetMap contributors`;
    return;
  }
  const activeAttrs = activeManifest.sources
    .filter((s) => s.status === "used")
    .map((s) => `${s.attribution} (${s.license})`)
    .join(" · ");
  attrBar.textContent = `Data: ${activeAttrs} · Optional live satellite: © Esri`;
}

function disableGoogle3DTiles(clearStored = false) {
  if (googleTiles) {
    scene.remove(googleTiles.wrapper);
    googleTiles.dispose();
    googleTiles = null;
  }
  if (clearStored) {
    localStorage.removeItem(GMAPS_STORAGE_KEY);
    gmapsKeyInput.value = "";
  }
  tilesStatusEl.textContent = "Off · using open data stack";
  tilesStatusEl.className = "tiles-status";
  btnClearTiles.classList.add("hidden");
  tilesOffsetRow.classList.add("hidden");
  setOpenLayerVisibilityFor3DTiles(false);
  updateAttributionBar();
}

function enableGoogle3DTiles(apiKey: string) {
  const key = apiKey.trim();
  if (!key || !activeManifest) return;
  disableGoogle3DTiles(false);
  localStorage.setItem(GMAPS_STORAGE_KEY, key);
  tilesStatusEl.textContent = "Connecting…";
  tilesStatusEl.className = "tiles-status";
  btnClearTiles.classList.remove("hidden");
  tilesOffsetRow.classList.remove("hidden");

  googleTiles = createGoogle3DTilesLayer(key, activeManifest, camera, renderer, (msg, isErr) => {
    tilesStatusEl.textContent = msg;
    tilesStatusEl.className = `tiles-status ${isErr ? "err" : msg.startsWith("Active") ? "ok" : ""}`;
    if (isErr) {
      setOpenLayerVisibilityFor3DTiles(false);
    } else if (msg.startsWith("Active")) {
      setOpenLayerVisibilityFor3DTiles(true);
    }
    updateAttributionBar();
  });
  googleTiles.setManualOffsetY(parseFloat(tilesOffsetSlider.value) || 0);
  scene.add(googleTiles.wrapper);
  setOpenLayerVisibilityFor3DTiles(true);
  updateAttributionBar();
}

function formatHour(h: number): string {
  const hh = Math.floor(h);
  const mm = Math.round((h - hh) * 60);
  return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
}

function updateLighting(hour: number) {
  timeLabel.textContent = formatHour(hour);
  if (!activeManifest) return;
  const { lat, lon } = activeManifest.origin_wgs84;
  const { direction, elevationDeg } = computeSunDirection(
    lat,
    lon,
    hour,
    activeManifest.local_utc_offset
  );
  const dist = 260;
  sunLight.position.copy(direction).multiplyScalar(dist);

  // Sky / mood ramp based on real solar elevation
  const tDay = THREE.MathUtils.clamp((elevationDeg + 4) / 30, 0, 1);
  const tGolden = THREE.MathUtils.clamp(1 - Math.abs(elevationDeg - 6) / 14, 0, 1);

  const skyNight = new THREE.Color(0x0b1324);
  const skyDay = new THREE.Color(0x88b9e6);
  const skyGold = new THREE.Color(0xf0b27a);
  const sky = skyNight.clone().lerp(skyDay, tDay).lerp(skyGold, tGolden * 0.45);
  scene.background = sky;
  if (scene.fog instanceof THREE.FogExp2) {
    scene.fog.color.copy(sky).lerp(new THREE.Color(0xe6eef6), 0.2 * tDay);
  }

  sunLight.intensity = Math.max(0.1, tDay * 2.25);
  sunLight.color.setRGB(1.0, 0.78 + 0.2 * (1 - tGolden * 0.6), 0.6 + 0.36 * (1 - tGolden * 0.8));
  hemiLight.intensity = 0.24 + 0.62 * tDay;

  if (builtWorld) {
    const lampGlow = THREE.MathUtils.clamp((10 - elevationDeg) / 12, 0, 1.8);
    builtWorld.lampLights.forEach((m) => (m.emissiveIntensity = lampGlow));
  }
}

function setMode(mode: NavMode) {
  navMode = mode;
  hudMode.textContent = mode.toUpperCase();
  document.getElementById("btn-mode-walk")!.classList.toggle("active", mode === "walk");
  document.getElementById("btn-mode-fly")!.classList.toggle("active", mode === "fly");
  document.getElementById("btn-mode-orbit")!.classList.toggle("active", mode === "orbit");

  if (mode === "orbit") {
    document.exitPointerLock?.();
    orbitControls.enabled = true;
    const h = activeManifest?.stats.area_width_m ?? 300;
    camera.position.set(h * 0.55, h * 0.48, h * 0.65);
    orbitControls.target.set(0, 6, 0);
    orbitControls.update();
  } else {
    orbitControls.enabled = false;
    if (mode === "walk" && activeCollider) {
      const gy = activeCollider.sampleWalkableY(playerPos.x, playerPos.z);
      playerPos.y = gy + EYE_HEIGHT;
      velY = 0;
      grounded = true;
    } else if (mode === "fly" && playerPos.y < 10) {
      playerPos.y = 26;
      pitch = -0.35;
    }
    syncCameraFromPlayer();
  }
}

function resetSpawn() {
  if (!activeManifest || !activeCollider) return;
  const sp = activeManifest.spawn;
  const sx = sp.east;
  const sz = -sp.north;
  const resolved = activeCollider.resolve(sx, sz, PLAYER_RADIUS);
  const gy = activeCollider.sampleWalkableY(resolved.x, resolved.z);
  playerPos.set(resolved.x, gy + EYE_HEIGHT, resolved.z);
  yaw = -THREE.MathUtils.degToRad(sp.heading_deg || 0);
  pitch = 0.04;
  velY = 0;
  grounded = true;
  setMode("walk");
}

function syncCameraFromPlayer() {
  camera.position.copy(playerPos);
  const euler = new THREE.Euler(pitch, yaw, 0, "YXZ");
  camera.quaternion.setFromEuler(euler);
}

function showInspector(payload: InspectPayload) {
  inspCard.classList.remove("hidden");
  inspBadge.textContent = payload.provenance.toUpperCase();
  inspBadge.className = `prov-badge ${payload.provenance}`;
  inspTitle.textContent = payload.title;
  inspBody.innerHTML = "";
  for (const [k, v] of payload.fields) {
    const dt = document.createElement("dt");
    dt.textContent = k;
    const dd = document.createElement("dd");
    dd.textContent = v;
    inspBody.append(dt, dd);
  }
}

function renderMetadataUI(m: SceneManifest) {
  sceneSubtitle.textContent = `${m.name} · ${m.region}`;
  const st = m.stats;
  const prov = st.buildings_provenance;
  const realPct = st.buildings_total ? Math.round(((prov.real + prov.estimated) / st.buildings_total) * 100) : 0;

  statsEl.innerHTML = `
    <div class="stat-box"><div class="stat-val">${st.buildings_total}</div><div class="stat-lbl">Buildings</div></div>
    <div class="stat-box"><div class="stat-val">${st.trees_total}</div><div class="stat-lbl">Trees (OSM+CHM)</div></div>
    <div class="stat-box"><div class="stat-val">${st.barriers_total}</div><div class="stat-lbl">Fences & Walls</div></div>
    <div class="stat-box"><div class="stat-val">${st.terrain_relief_m.toFixed(1)}m</div><div class="stat-lbl">DEM Relief</div></div>
    <div class="stat-box"><div class="stat-val">${st.roads_total}</div><div class="stat-lbl">Road Ways</div></div>
    <div class="stat-box"><div class="stat-val">${realPct}%</div><div class="stat-lbl">Measured/Est. H</div></div>
  `;

  sourcesEl.innerHTML = m.sources
    .map(
      (s) => `
      <div class="source-row" title="${s.license} — ${s.notes || ""}">
        <span class="source-name">${s.name}</span>
        <span class="source-tag ${s.status}">${s.status}</span>
      </div>`
    )
    .join("");

  updateAttributionBar();

  if (m.files.glb) {
    btnGlb.href = `./scenes/${m.id}/${m.files.glb}`;
    btnGlb.classList.remove("hidden");
  } else {
    btnGlb.classList.add("hidden");
  }
}

function drawMinimap() {
  if (!activeManifest || !activeWorldData || !activeCollider) return;
  const ctx = minimapCtx;
  const w = minimapCanvas.width;
  const h = minimapCanvas.height;
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = "#0e1722";
  ctx.fillRect(0, 0, w, h);

  const halfW = activeCollider.terrain.width_m * 0.5;
  const halfD = activeCollider.terrain.depth_m * 0.5;
  const scale = Math.min((w - 12) / (halfW * 2), (h - 12) / (halfD * 2));
  const tx = (x: number) => w * 0.5 + x * scale;
  const tz = (z: number) => h * 0.5 + z * scale;

  // Roads
  ctx.strokeStyle = "#334155";
  ctx.lineWidth = 2;
  for (const r of activeWorldData.roads) {
    if (r.points.length < 2) continue;
    ctx.beginPath();
    r.points.forEach(([e, n], i) => {
      if (i === 0) ctx.moveTo(tx(e), tz(-n));
      else ctx.lineTo(tx(e), tz(-n));
    });
    ctx.stroke();
  }

  // Focus perimeter
  if (activeManifest.focus_corners_local.length >= 3) {
    ctx.strokeStyle = "rgba(56,189,248,0.85)";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    activeManifest.focus_corners_local.forEach(([e, n], i) => {
      if (i === 0) ctx.moveTo(tx(e), tz(-n));
      else ctx.lineTo(tx(e), tz(-n));
    });
    ctx.closePath();
    ctx.stroke();
  }

  // Buildings
  ctx.fillStyle = "#64748b";
  for (const b of activeWorldData.buildings) {
    if (b.polygon.length < 3) continue;
    ctx.beginPath();
    b.polygon.forEach(([e, n], i) => {
      if (i === 0) ctx.moveTo(tx(e), tz(-n));
      else ctx.lineTo(tx(e), tz(-n));
    });
    ctx.closePath();
    ctx.fill();
  }

  // Trees
  ctx.fillStyle = "#22c55e";
  for (const t of activeWorldData.trees) {
    ctx.beginPath();
    ctx.arc(tx(t.east), tz(-t.north), 1.6, 0, Math.PI * 2);
    ctx.fill();
  }

  // Player dot + heading cone
  const px = tx(navMode === "orbit" ? orbitControls.target.x : playerPos.x);
  const pz = tz(navMode === "orbit" ? orbitControls.target.z : playerPos.z);
  if (navMode !== "orbit") {
    const fx = -Math.sin(yaw);
    const fz = -Math.cos(yaw);
    ctx.fillStyle = "rgba(56,189,248,0.32)";
    ctx.beginPath();
    ctx.moveTo(px, pz);
    const baseA = Math.atan2(fz, fx);
    ctx.arc(px, pz, 16, baseA - 0.45, baseA + 0.45);
    ctx.closePath();
    ctx.fill();
  }
  ctx.fillStyle = "#38bdf8";
  ctx.beginPath();
  ctx.arc(px, pz, 3.5, 0, Math.PI * 2);
  ctx.fill();
}

async function loadScene(sceneId: string) {
  loadingOverlay.classList.remove("fade-out");
  loadingStatus.textContent = `Loading digital twin "${sceneId}"…`;

  const base = `./scenes/${sceneId}`;
  const [manifest, terrain, world] = await Promise.all([
    fetch(`${base}/scene.json`).then((r) => r.json()) as Promise<SceneManifest>,
    fetch(`${base}/terrain.json`).then((r) => r.json()) as Promise<TerrainData>,
    fetch(`${base}/world.json`).then((r) => r.json()) as Promise<WorldData>,
  ]);

  if (builtWorld) {
    scene.remove(builtWorld.root);
    builtWorld.dispose();
    builtWorld = null;
  }
  const prevGmapsKey = googleTiles ? gmapsKeyInput.value || localStorage.getItem(GMAPS_STORAGE_KEY) : null;
  if (googleTiles) disableGoogle3DTiles(false);

  activeManifest = manifest;
  activeWorldData = world;
  activeCollider = new WorldCollider(
    terrain,
    world.buildings,
    world.barriers,
    world.trees,
    world.roads,
    world.props
  );

  builtWorld = buildWorld(manifest, terrain, world, activeCollider, textures);
  builtWorld.treesGroup.visible = chkTrees.checked;
  builtWorld.setShowFences(true, chkFences.checked);
  builtWorld.labelsGroup.visible = chkLabels.checked;
  builtWorld.boundaryGroup.visible = chkBoundary.checked;
  builtWorld.setProvenanceMode(chkProvenance.checked);
  scene.add(builtWorld.root);

  timeSlider.value = String(manifest.default_time_hour ?? 16.5);
  updateLighting(parseFloat(timeSlider.value));
  renderMetadataUI(manifest);
  resetSpawn();
  // Start in crisp elevated Orbit view so the real aerial neighborhood is immediately recognizable!
  setMode("orbit");
  const wSpan = activeManifest.stats.area_width_m ?? 280;
  orbitControls.target.set(0, 4, 0);
  camera.position.set(wSpan * 0.42, wSpan * 0.48, wSpan * 0.52);
  orbitControls.update();
  sceneSelect.value = sceneId;

  // Always apply live high-res z19 satellite onto ground + roofs by default
  const bm = basemapSelect.value as BasemapMode;
  if (bm !== "vector") await builtWorld.setBasemap(bm);

  // Restore Google Photorealistic 3D Tiles seamlessly when switching territories
  const keyToUse = prevGmapsKey || gmapsKeyInput.value.trim();
  if (keyToUse && (prevGmapsKey || localStorage.getItem(GMAPS_STORAGE_KEY))) {
    enableGoogle3DTiles(keyToUse);
  }

  loadingOverlay.classList.add("fade-out");
}

function stepWalkPhysics(forwardInput: number, rightInput: number, dt: number): boolean {
  if (!activeCollider) return false;
  const speed = keys.has("ShiftLeft") || keys.has("ShiftRight") ? 9.5 : 4.6;
  const fx = -Math.sin(yaw);
  const fz = -Math.cos(yaw);
  const rx = Math.cos(yaw);
  const rz = -Math.sin(yaw);

  let dx = fx * forwardInput + rx * rightInput;
  let dz = fz * forwardInput + rz * rightInput;
  const ln = Math.hypot(dx, dz);
  if (ln > 1e-4) {
    dx = (dx / ln) * speed * dt;
    dz = (dz / ln) * speed * dt;
  }

  const next = activeCollider.resolve(playerPos.x + dx, playerPos.z + dz, PLAYER_RADIUS);
  playerPos.x = next.x;
  playerPos.z = next.z;

  let groundY = activeCollider.sampleWalkableY(playerPos.x, playerPos.z);
  if (googleTiles && googleTiles.getStats().loaded) {
    groundY = googleTiles.sampleMeshY(playerPos.x, playerPos.z, groundY);
  }
  if (grounded) {
    playerPos.y = THREE.MathUtils.lerp(playerPos.y, groundY + EYE_HEIGHT, Math.min(1, dt * 16));
    velY = 0;
  } else {
    velY -= GRAVITY * dt;
    playerPos.y += velY * dt;
    if (playerPos.y <= groundY + EYE_HEIGHT) {
      playerPos.y = groundY + EYE_HEIGHT;
      velY = 0;
      grounded = true;
    }
  }
  return next.hit;
}

// Input listeners
window.addEventListener("resize", () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
});

window.addEventListener("keydown", (e) => {
  if ((e.target as HTMLElement)?.tagName === "INPUT" || (e.target as HTMLElement)?.tagName === "SELECT") {
    return;
  }
  keys.add(e.code);
  if (e.code === "KeyF") setMode(navMode === "fly" ? "walk" : "fly");
  if (e.code === "KeyO") setMode(navMode === "orbit" ? "walk" : "orbit");
  if (e.code === "KeyV") setMode("walk");
  if (e.code === "KeyP") {
    chkProvenance.checked = !chkProvenance.checked;
    chkProvenance.dispatchEvent(new Event("change"));
  }
  if (e.code === "Space" && navMode === "walk" && grounded) {
    velY = JUMP_SPEED;
    grounded = false;
  }
});

window.addEventListener("keyup", (e) => keys.delete(e.code));

canvas.addEventListener("mousedown", (e) => {
  if (navMode === "orbit") return;
  isDragging = true;
  lastMouseX = e.clientX;
  lastMouseY = e.clientY;
  dragDist = 0;
});

window.addEventListener("mousemove", (e) => {
  if (navMode === "orbit") return;
  if (document.pointerLockElement === canvas) {
    yaw -= e.movementX * 0.0022;
    pitch = THREE.MathUtils.clamp(pitch - e.movementY * 0.0022, -Math.PI * 0.46, Math.PI * 0.46);
  } else if (isDragging) {
    const dx = e.clientX - lastMouseX;
    const dy = e.clientY - lastMouseY;
    lastMouseX = e.clientX;
    lastMouseY = e.clientY;
    dragDist += Math.hypot(dx, dy);
    yaw -= dx * 0.004;
    pitch = THREE.MathUtils.clamp(pitch - dy * 0.004, -Math.PI * 0.46, Math.PI * 0.46);
  }
});

window.addEventListener("mouseup", (e) => {
  if (!isDragging) return;
  isDragging = false;
  if (dragDist < 5 && builtWorld) {
    // Raycast click-to-inspect
    const ndc = new THREE.Vector2(
      (e.clientX / window.innerWidth) * 2 - 1,
      -(e.clientY / window.innerHeight) * 2 + 1
    );
    raycaster.setFromCamera(ndc, camera);
    const hits = raycaster.intersectObjects(builtWorld.pickables, false);
    if (hits.length > 0 && hits[0].object.userData.inspect) {
      showInspector(hits[0].object.userData.inspect as InspectPayload);
    }
  }
});

document.addEventListener("pointerlockchange", () => {
  document.body.classList.toggle("pointer-locked", document.pointerLockElement === canvas);
});

// UI controls wiring
document.getElementById("btn-mode-walk")!.addEventListener("click", () => setMode("walk"));
document.getElementById("btn-mode-fly")!.addEventListener("click", () => setMode("fly"));
document.getElementById("btn-mode-orbit")!.addEventListener("click", () => setMode("orbit"));
document.getElementById("btn-reset-spawn")!.addEventListener("click", resetSpawn);
document.getElementById("btn-toggle-panel")!.addEventListener("click", () => {
  controlPanel.classList.toggle("hidden");
});
document.getElementById("insp-close")!.addEventListener("click", () => {
  inspCard.classList.add("hidden");
});
sceneSelect.addEventListener("change", () => loadScene(sceneSelect.value));
timeSlider.addEventListener("input", () => updateLighting(parseFloat(timeSlider.value)));
basemapSelect.addEventListener("change", () => builtWorld?.setBasemap(basemapSelect.value as BasemapMode));
chkProvenance.addEventListener("change", () => {
  builtWorld?.setProvenanceMode(chkProvenance.checked);
  provLegend.classList.toggle("hidden", !chkProvenance.checked);
});
chkTrees.addEventListener("change", () => {
  if (builtWorld) builtWorld.treesGroup.visible = chkTrees.checked;
});
chkFences.addEventListener("change", () => {
  if (builtWorld) builtWorld.setShowFences(true, chkFences.checked);
});
chkLabels.addEventListener("change", () => {
  if (builtWorld) builtWorld.labelsGroup.visible = chkLabels.checked;
});
chkBoundary.addEventListener("change", () => {
  if (builtWorld) builtWorld.boundaryGroup.visible = chkBoundary.checked;
});
chkShadows.addEventListener("change", () => {
  renderer.shadowMap.enabled = chkShadows.checked;
  sunLight.castShadow = chkShadows.checked;
});

btnLoadTiles.addEventListener("click", () => {
  const key = gmapsKeyInput.value.trim() || localStorage.getItem(GMAPS_STORAGE_KEY) || "";
  if (!key) {
    tilesStatusEl.textContent = "Paste a Google Map Tiles API key first";
    tilesStatusEl.className = "tiles-status err";
    return;
  }
  enableGoogle3DTiles(key);
});
btnClearTiles.addEventListener("click", () => disableGoogle3DTiles(true));
tilesOffsetSlider.addEventListener("input", () => {
  const v = parseFloat(tilesOffsetSlider.value) || 0;
  tilesOffsetLabel.textContent = `${v >= 0 ? "+" : ""}${v.toFixed(1)} m`;
  googleTiles?.setManualOffsetY(v);
});

// Expose verification hook
window.__royoterra = {
  getState: () => ({
    sceneId: activeManifest?.id ?? null,
    mode: navMode,
    cameraPos: camera.position.toArray().map((v) => Number(v.toFixed(2))),
    playerPos: playerPos.toArray().map((v) => Number(v.toFixed(2))),
    yawDeg: Number(THREE.MathUtils.radToDeg(yaw).toFixed(1)),
    pitchDeg: Number(THREE.MathUtils.radToDeg(pitch).toFixed(1)),
    fps: currentFps,
    stats: activeManifest?.stats ?? null,
    colliders: activeCollider?.counts ?? null,
  }),
  setMode,
  setCameraPose: (x, y, z, yawDeg, pitchDeg) => {
    navMode = "fly";
    orbitControls.enabled = false;
    playerPos.set(x, y, z);
    yaw = THREE.MathUtils.degToRad(yawDeg);
    pitch = THREE.MathUtils.degToRad(pitchDeg);
    syncCameraFromPlayer();
  },
  setOrbitPose: (pos, target) => {
    navMode = "orbit";
    hudMode.textContent = "ORBIT";
    document.getElementById("btn-mode-walk")!.classList.remove("active");
    document.getElementById("btn-mode-fly")!.classList.remove("active");
    document.getElementById("btn-mode-orbit")!.classList.add("active");
    orbitControls.enabled = true;
    camera.position.set(pos[0], pos[1], pos[2]);
    orbitControls.target.set(target[0], target[1], target[2]);
    orbitControls.update();
  },
  setProvenance: (enabled) => {
    chkProvenance.checked = enabled;
    builtWorld?.setProvenanceMode(enabled);
    provLegend.classList.toggle("hidden", !enabled);
  },
  setBasemap: async (mode) => {
    basemapSelect.value = mode;
    await builtWorld?.setBasemap(mode);
  },
  loadScene,
  setTimeHour: (h) => {
    timeSlider.value = String(h);
    updateLighting(h);
  },
  stepWalk: (fwd, right, dt, steps) => {
    const start = playerPos.clone();
    let hitAny = false;
    for (let i = 0; i < steps; i++) {
      if (stepWalkPhysics(fwd, right, dt)) hitAny = true;
    }
    syncCameraFromPlayer();
    return {
      moved: Number(playerPos.distanceTo(start).toFixed(3)),
      hitAny,
      pos: [Number(playerPos.x.toFixed(2)), Number(playerPos.y.toFixed(2)), Number(playerPos.z.toFixed(2))],
    };
  },
  getCollisionCounts: () => activeCollider?.counts ?? {},
  getGoogleTilesDebug: () => {
    if (!googleTiles) return null;
    const box = new THREE.Box3().setFromObject(googleTiles.wrapper);
    let meshes = 0;
    googleTiles.tiles.group.traverse((o) => {
      if ((o as THREE.Mesh).isMesh) meshes++;
    });
    return {
      ...googleTiles.getStats(),
      meshes,
      wrapperPosY: Number(googleTiles.wrapper.position.y.toFixed(2)),
      bboxMin: box.min.toArray().map((v) => Number(v.toFixed(1))),
      bboxMax: box.max.toArray().map((v) => Number(v.toFixed(1))),
    };
  },
};

// Render loop
let lastFrame = performance.now();
function animate(now: number) {
  requestAnimationFrame(animate);
  const dt = Math.min(0.05, (now - lastFrame) / 1000);
  lastFrame = now;

  if (navMode === "walk") {
    const fwd = (keys.has("KeyW") || keys.has("ArrowUp") ? 1 : 0) - (keys.has("KeyS") || keys.has("ArrowDown") ? 1 : 0);
    const right = (keys.has("KeyD") || keys.has("ArrowRight") ? 1 : 0) - (keys.has("KeyA") || keys.has("ArrowLeft") ? 1 : 0);
    stepWalkPhysics(fwd, right, dt);
    syncCameraFromPlayer();
  } else if (navMode === "fly") {
    const speed = keys.has("ShiftLeft") || keys.has("ShiftRight") ? 38.0 : 18.0;
    const fwd = (keys.has("KeyW") || keys.has("ArrowUp") ? 1 : 0) - (keys.has("KeyS") || keys.has("ArrowDown") ? 1 : 0);
    const right = (keys.has("KeyD") || keys.has("ArrowRight") ? 1 : 0) - (keys.has("KeyA") || keys.has("ArrowLeft") ? 1 : 0);
    const up = (keys.has("KeyE") || keys.has("Space") ? 1 : 0) - (keys.has("KeyQ") || keys.has("KeyC") ? 1 : 0);
    const forwardVec = new THREE.Vector3(0, 0, -1).applyEuler(new THREE.Euler(pitch, yaw, 0, "YXZ"));
    const rightVec = new THREE.Vector3(1, 0, 0).applyEuler(new THREE.Euler(0, yaw, 0, "YXZ"));
    playerPos.addScaledVector(forwardVec, fwd * speed * dt);
    playerPos.addScaledVector(rightVec, right * speed * dt);
    playerPos.y = Math.max(1.5, playerPos.y + up * speed * dt);
    syncCameraFromPlayer();
  } else {
    orbitControls.update();
  }

  if (googleTiles) {
    googleTiles.update(camera, renderer);
    if (fpsFrames === 0) updateAttributionBar();
  }

  renderer.render(scene, camera);
  drawMinimap();

  fpsFrames++;
  if (now - fpsTimer >= 500) {
    currentFps = Math.round((fpsFrames * 1000) / (now - fpsTimer));
    hudFps.textContent = `${currentFps} FPS`;
    fpsFrames = 0;
    fpsTimer = now;
  }
}

async function init() {
  try {
    // Support optional BYO key via URL query (?gmaps_key=...) without storing it in repo
    const params = new URLSearchParams(window.location.search);
    const urlKey = params.get("gmaps_key")?.trim();
    const storedKey = urlKey || localStorage.getItem(GMAPS_STORAGE_KEY) || "";
    if (storedKey) {
      gmapsKeyInput.value = storedKey;
      if (urlKey) {
        localStorage.setItem(GMAPS_STORAGE_KEY, urlKey);
        params.delete("gmaps_key");
        const cleanQuery = params.toString();
        window.history.replaceState({}, "", `${window.location.pathname}${cleanQuery ? `?${cleanQuery}` : ""}`);
      }
    }

    const idx = (await fetch("./scenes/index.json").then((r) => r.json())) as { scenes: SceneIndexEntry[] };
    sceneSelect.innerHTML = idx.scenes
      .map((s) => `<option value="${s.id}">${s.name}</option>`)
      .join("");
    const requested = params.get("scene");
    const first =
      requested && idx.scenes.some((s) => s.id === requested)
        ? requested
        : idx.scenes.find((s) => s.id === "san_miguel_4manzanas")?.id ?? idx.scenes[0]?.id;
    if (first) await loadScene(first);
  } catch (err) {
    loadingStatus.textContent = `Failed to load scenes: ${String(err)}`;
  }
  requestAnimationFrame(animate);
}

init();
