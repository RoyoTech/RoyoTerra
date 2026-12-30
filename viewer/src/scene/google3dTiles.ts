import * as THREE from "three";
import { TilesRenderer } from "3d-tiles-renderer";
import { GoogleCloudAuthPlugin } from "3d-tiles-renderer/core/plugins";
import {
  GLTFExtensionsPlugin,
  ReorientationPlugin,
  TileCompressionPlugin,
  UnloadTilesPlugin,
} from "3d-tiles-renderer/three/plugins";
import { DRACOLoader } from "three/examples/jsm/loaders/DRACOLoader.js";
import type { SceneManifest } from "../types";

export interface Google3DTilesHandle {
  wrapper: THREE.Group;
  tiles: TilesRenderer;
  update: (camera: THREE.PerspectiveCamera, renderer: THREE.WebGLRenderer) => void;
  setManualOffsetY: (offsetM: number) => void;
  sampleMeshY: (x: number, z: number, fallbackY: number) => number;
  getAttributionText: () => string;
  getStats: () => {
    loaded: boolean;
    autoGroundOffsetM: number;
    tilesLoaded: number;
    tilesActive: number;
    error: string | null;
  };
  dispose: () => void;
}

const DRACO_DECODER_URL = "https://www.gstatic.com/draco/versioned/decoders/1.5.7/";

/**
 * Streams Google Photorealistic 3D Tiles (OGC 3D Tiles) directly into the user's browser
 * using their own API key. Never caches or redistributes tile meshes.
 *
 * Alignment:
 * - `ReorientationPlugin` places the tangent frame at origin with +X=West, +Y=Up, +Z=North.
 * - `wrapper.rotation.y = Math.PI` rotates 180° around +Y to match RoyoTerra's
 *   +X=East, +Y=Up, +Z=South frame.
 * - Geoid grounding is strictly clamped to ±120 m (global EGM2008 undulation bounds:
 *   -107 m to +85 m) so coarse Earth-chord triangles can NEVER shift the globe by kilometers.
 */
export function createGoogle3DTilesLayer(
  apiKey: string,
  manifest: SceneManifest,
  camera: THREE.PerspectiveCamera,
  renderer: THREE.WebGLRenderer,
  onStatus: (status: string, isError?: boolean) => void
): Google3DTilesHandle {
  const wrapper = new THREE.Group();
  wrapper.name = "google_photorealistic_3d_tiles";
  wrapper.rotation.y = Math.PI;

  const tiles = new TilesRenderer();
  tiles.registerPlugin(
    new GoogleCloudAuthPlugin({
      apiToken: apiKey,
      autoRefreshToken: true,
      useRecommendedSettings: true,
    })
  );

  const dracoLoader = new DRACOLoader();
  dracoLoader.setDecoderPath(DRACO_DECODER_URL);
  tiles.registerPlugin(
    new GLTFExtensionsPlugin({
      dracoLoader,
    })
  );
  tiles.registerPlugin(new TileCompressionPlugin());
  tiles.registerPlugin(new UnloadTilesPlugin());
  tiles.registerPlugin(
    new ReorientationPlugin({
      lat: THREE.MathUtils.degToRad(manifest.origin_wgs84.lat),
      lon: THREE.MathUtils.degToRad(manifest.origin_wgs84.lon),
      height: manifest.origin_wgs84.min_elev_m,
      recenter: true,
    })
  );

  tiles.errorTarget = 4;
  tiles.setCamera(camera);
  tiles.setResolutionFromRenderer(camera, renderer);
  wrapper.add(tiles.group);

  let loadedRoot = false;
  let lastError: string | null = null;
  let autoGrounded = false;
  let autoGroundOffsetM = 0;
  let manualOffsetM = 0;
  let tilesLoadedCount = 0;
  let lastGroundAttempt = 0;

  const raycaster = new THREE.Raycaster();
  const downDir = new THREE.Vector3(0, -1, 0);

  function tryAutoGround() {
    if (autoGrounded || tilesLoadedCount < 4) return;
    wrapper.updateMatrixWorld(true);
    raycaster.set(new THREE.Vector3(0, 180, 0), downDir);
    const hits = raycaster.intersectObject(tiles.group, true);
    if (hits.length === 0) return;
    const hitY = hits[0].point.y;
    const targetY = (manifest.stats.terrain_relief_m || 0) * 0.4;
    const delta = targetY - hitY;
    // Clamp strictly within real global geoid undulation range (-120 m .. +120 m)
    // to reject coarse Earth-curvature chord hits from early low-LOD tiles!
    if (Math.abs(delta) > 120) return;
    autoGroundOffsetM = delta;
    wrapper.position.y = autoGroundOffsetM + manualOffsetM;
    autoGrounded = true;
    onStatus("Active — Google Photorealistic 3D Tiles");
  }

  tiles.addEventListener("load-root-tileset", () => {
    loadedRoot = true;
    lastError = null;
    onStatus("Connected — streaming photorealistic tiles…");
  });

  tiles.addEventListener("load-model", () => {
    tilesLoadedCount++;
    tryAutoGround();
  });

  tiles.addEventListener("load-error", (ev: unknown) => {
    const errObj = ev as { error?: { message?: string } };
    const msg = errObj?.error?.message || "Failed to load 3D Tiles (check API key & Map Tiles API)";
    if (!loadedRoot) {
      lastError = msg;
      onStatus(msg, true);
    }
  });

  onStatus("Connecting to Google Map Tiles API…");

  const update = (cam: THREE.PerspectiveCamera, ren: THREE.WebGLRenderer) => {
    cam.updateMatrixWorld();
    tiles.setCamera(cam);
    tiles.setResolutionFromRenderer(cam, ren);
    tiles.update();

    const now = performance.now();
    if (loadedRoot && !autoGrounded && now - lastGroundAttempt > 1000) {
      lastGroundAttempt = now;
      tryAutoGround();
    }
  };

  const setManualOffsetY = (offsetM: number) => {
    manualOffsetM = offsetM;
    wrapper.position.y = autoGroundOffsetM + manualOffsetM;
  };

  const sampleMeshY = (x: number, z: number, fallbackY: number): number => {
    wrapper.updateMatrixWorld(true);
    raycaster.set(new THREE.Vector3(x, fallbackY + 120, z), downDir);
    const hits = raycaster.intersectObject(tiles.group, true);
    if (hits.length > 0 && Math.abs(hits[0].point.y - fallbackY) < 120) {
      return hits[0].point.y;
    }
    return fallbackY;
  };

  const getAttributionText = (): string => {
    const out: { type: string; value: string }[] = [];
    tiles.getAttributions(out);
    const texts = out.map((a) => String(a.value || "")).filter(Boolean);
    return texts.length > 0
      ? `Google 3D Tiles · ${texts.join(" · ")}`
      : "Google Maps Platform Photorealistic 3D Tiles";
  };

  return {
    wrapper,
    tiles,
    update,
    setManualOffsetY,
    sampleMeshY,
    getAttributionText,
    getStats: () => ({
      loaded: loadedRoot,
      autoGroundOffsetM: Number(autoGroundOffsetM.toFixed(2)),
      tilesLoaded: tilesLoadedCount,
      tilesActive: (tiles as unknown as { stats?: { loaded?: number } }).stats?.loaded ?? tilesLoadedCount,
      error: lastError,
    }),
    dispose: () => {
      tiles.dispose();
      dracoLoader.dispose();
    },
  };
}
