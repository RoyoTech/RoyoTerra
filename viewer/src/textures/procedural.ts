import * as THREE from "three";

export interface TextureBundle {
  asphalt: THREE.CanvasTexture;
  sidewalk: THREE.CanvasTexture;
  grass: THREE.CanvasTexture;
  water: THREE.CanvasTexture;
  roofMetal: THREE.CanvasTexture;
  roofTile: THREE.CanvasTexture;
  roofSlate: THREE.CanvasTexture;
  wallFacadeHouse: THREE.CanvasTexture;
  wallFacadeCommercial: THREE.CanvasTexture;
  wallFacadeEuropean: THREE.CanvasTexture;
  fenceAlpha: THREE.CanvasTexture;
  masonryWall: THREE.CanvasTexture;
  dispose: () => void;
}

function makeCanvas(w: number, h: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d")!;
  return [c, ctx];
}

function seededRand(seed: number): () => number {
  let s = seed % 2147483647;
  if (s <= 0) s += 2147483646;
  return () => {
    s = (s * 16807) % 2147483647;
    return (s - 1) / 2147483646;
  };
}

function configureTex(canvas: HTMLCanvasElement, repeatX = 1, repeatY = 1): THREE.CanvasTexture {
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(repeatX, repeatY);
  tex.anisotropy = 4;
  return tex;
}

export function createProceduralTextures(): TextureBundle {
  const all: THREE.CanvasTexture[] = [];
  const reg = (t: THREE.CanvasTexture) => {
    all.push(t);
    return t;
  };

  // 1. Asphalt
  const [ac, actx] = makeCanvas(256, 256);
  const ar = seededRand(101);
  actx.fillStyle = "#3a3d42";
  actx.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 6500; i++) {
    const v = 42 + Math.floor(ar() * 44);
    actx.fillStyle = `rgb(${v},${v + 1},${v + 4})`;
    actx.fillRect(ar() * 256, ar() * 256, 2, 2);
  }
  const asphalt = reg(configureTex(ac, 1, 1));

  // 2. Sidewalk concrete slabs
  const [sc, sctx] = makeCanvas(256, 256);
  const sr = seededRand(202);
  sctx.fillStyle = "#c8c5bd";
  sctx.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 3200; i++) {
    const v = 180 + Math.floor(sr() * 34);
    sctx.fillStyle = `rgb(${v},${v - 2},${v - 7})`;
    sctx.fillRect(sr() * 256, sr() * 256, 2, 2);
  }
  sctx.strokeStyle = "rgba(85,82,76,0.38)";
  sctx.lineWidth = 2;
  for (let p = 0; p <= 256; p += 64) {
    sctx.beginPath();
    sctx.moveTo(p, 0);
    sctx.lineTo(p, 256);
    sctx.stroke();
    sctx.beginPath();
    sctx.moveTo(0, p);
    sctx.lineTo(256, p);
    sctx.stroke();
  }
  const sidewalk = reg(configureTex(sc, 1, 1));

  // 3. Grass
  const [gc, gctx] = makeCanvas(256, 256);
  const gr = seededRand(303);
  gctx.fillStyle = "#6e8e52";
  gctx.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 5000; i++) {
    const g = 115 + Math.floor(gr() * 48);
    gctx.fillStyle = `rgb(${84 + Math.floor(gr() * 30)},${g},${56 + Math.floor(gr() * 26)})`;
    gctx.fillRect(gr() * 256, gr() * 256, 2, 3);
  }
  const grass = reg(configureTex(gc, 4, 4));

  // 4. Water
  const [wc, wctx] = makeCanvas(256, 256);
  wctx.fillStyle = "#2d92c4";
  wctx.fillRect(0, 0, 256, 256);
  wctx.strokeStyle = "rgba(255,255,255,0.22)";
  wctx.lineWidth = 3;
  for (let y = 16; y < 256; y += 28) {
    wctx.beginPath();
    for (let x = 0; x <= 256; x += 8) {
      wctx.lineTo(x, y + Math.sin((x + y) * 0.08) * 4);
    }
    wctx.stroke();
  }
  const water = reg(configureTex(wc, 2, 2));

  // 5. Corrugated zinc/metal roof
  const [rmc, rmctx] = makeCanvas(256, 256);
  rmctx.fillStyle = "#d8dce0";
  rmctx.fillRect(0, 0, 256, 256);
  for (let x = 0; x < 256; x += 12) {
    const grad = rmctx.createLinearGradient(x, 0, x + 12, 0);
    grad.addColorStop(0, "rgba(0,0,0,0.18)");
    grad.addColorStop(0.5, "rgba(255,255,255,0.14)");
    grad.addColorStop(1, "rgba(0,0,0,0.18)");
    rmctx.fillStyle = grad;
    rmctx.fillRect(x, 0, 12, 256);
  }
  const roofMetal = reg(configureTex(rmc, 1, 1));

  // 6. Terracotta clay tiles
  const [rtc, rtctx] = makeCanvas(256, 256);
  rtctx.fillStyle = "#e0d8d2";
  rtctx.fillRect(0, 0, 256, 256);
  for (let y = 0; y < 256; y += 24) {
    const offset = ((y / 24) % 2) * 16;
    for (let x = -16; x < 272; x += 32) {
      const grad = rtctx.createLinearGradient(x + offset, y, x + offset + 32, y);
      grad.addColorStop(0, "rgba(0,0,0,0.22)");
      grad.addColorStop(0.45, "rgba(255,255,255,0.14)");
      grad.addColorStop(1, "rgba(0,0,0,0.24)");
      rtctx.fillStyle = grad;
      rtctx.fillRect(x + offset, y, 30, 22);
      rtctx.fillStyle = "rgba(0,0,0,0.24)";
      rtctx.fillRect(x + offset, y + 21, 32, 3);
    }
  }
  const roofTile = reg(configureTex(rtc, 1, 1));

  // 7. European slate roof
  const [rsl, rslctx] = makeCanvas(256, 256);
  rslctx.fillStyle = "#c8ccd4";
  rslctx.fillRect(0, 0, 256, 256);
  const slr = seededRand(707);
  for (let y = 0; y < 256; y += 16) {
    const off = ((y / 16) % 2) * 12;
    for (let x = -12; x < 268; x += 24) {
      const v = 185 + Math.floor(slr() * 40);
      rslctx.fillStyle = `rgb(${v},${v + 2},${v + 6})`;
      rslctx.fillRect(x + off, y, 22, 14);
    }
  }
  const roofSlate = reg(configureTex(rsl, 1, 1));

  // 8. Residential stucco facade (greyscale neutral base so vertex/material color tints cleanly!)
  const [hc, hctx] = makeCanvas(512, 512);
  const hr = seededRand(808);
  hctx.fillStyle = "#f2f0ec";
  hctx.fillRect(0, 0, 512, 512);
  for (let i = 0; i < 4000; i++) {
    const v = 228 + Math.floor(hr() * 24);
    hctx.fillStyle = `rgb(${v},${v},${v - 2})`;
    hctx.fillRect(hr() * 512, hr() * 512, 3, 3);
  }
  // Subtle stucco base plinth
  hctx.fillStyle = "#b8b4ac";
  hctx.fillRect(0, 466, 512, 46);
  // Subtle floor lines & cornice
  hctx.fillStyle = "rgba(80,76,70,0.22)";
  hctx.fillRect(0, 252, 512, 8);
  hctx.fillRect(0, 0, 512, 10);

  // Two stories of windows with sills and dark reflective panes
  for (const rowY of [56, 294]) {
    for (let col = 0; col < 4; col++) {
      const wx = 34 + col * 124;
      const ww = 66;
      const wh = rowY === 294 ? 98 : 92;
      // Ground floor door in column 1
      if (rowY === 294 && col === 1) {
        hctx.fillStyle = "#6c635b";
        hctx.fillRect(wx + 6, 326, 58, 186);
        hctx.fillStyle = "#4f4740";
        hctx.fillRect(wx + 12, 334, 46, 174);
        hctx.fillStyle = "#d0cbc2";
        hctx.fillRect(wx + 48, 418, 6, 6);
        continue;
      }
      // Outer trim
      hctx.fillStyle = "#dcd9d2";
      hctx.fillRect(wx - 5, rowY - 5, ww + 10, wh + 10);
      // Glass
      const wg = hctx.createLinearGradient(wx, rowY, wx + ww, rowY + wh);
      wg.addColorStop(0, "#3b4c5e");
      wg.addColorStop(0.5, "#516980");
      wg.addColorStop(1, "#2a3542");
      hctx.fillStyle = wg;
      hctx.fillRect(wx, rowY, ww, wh);
      // Mullion cross
      hctx.fillStyle = "#e6e3dc";
      hctx.fillRect(wx + ww / 2 - 2, rowY, 4, wh);
      hctx.fillRect(wx, rowY + wh * 0.48, ww, 4);
      // Sill shadow
      hctx.fillStyle = "rgba(0,0,0,0.28)";
      hctx.fillRect(wx - 5, rowY + wh + 5, ww + 10, 6);
    }
  }
  const wallFacadeHouse = reg(configureTex(hc, 1, 1));

  // 9. Commercial storefront facade
  const [cc, cctx] = makeCanvas(512, 512);
  cctx.fillStyle = "#eceae4";
  cctx.fillRect(0, 0, 512, 512);
  cctx.fillStyle = "#9fa5ab";
  cctx.fillRect(0, 290, 512, 222);
  // Wide storefront glazing
  for (let i = 0; i < 3; i++) {
    const gx = 20 + i * 164;
    const gg = cctx.createLinearGradient(gx, 326, gx + 144, 502);
    gg.addColorStop(0, "#2f465c");
    gg.addColorStop(0.6, "#4e6d87");
    gg.addColorStop(1, "#223140");
    cctx.fillStyle = gg;
    cctx.fillRect(gx, 326, 144, 174);
    cctx.fillStyle = "rgba(255,255,255,0.16)";
    cctx.beginPath();
    cctx.moveTo(gx + 10, 500);
    cctx.lineTo(gx + 60, 326);
    cctx.lineTo(gx + 86, 326);
    cctx.lineTo(gx + 36, 500);
    cctx.fill();
  }
  // Upper fascia band
  cctx.fillStyle = "#6d747d";
  cctx.fillRect(0, 278, 512, 34);
  // Upper floor office windows
  for (let r = 0; r < 2; r++) {
    const wy = 36 + r * 116;
    for (let c = 0; c < 4; c++) {
      const wx = 26 + c * 124;
      cctx.fillStyle = "#3f5368";
      cctx.fillRect(wx, wy, 90, 74);
      cctx.fillStyle = "#d9d8d2";
      cctx.fillRect(wx + 43, wy, 4, 74);
    }
  }
  const wallFacadeCommercial = reg(configureTex(cc, 1, 1));

  // 10. European Haussmann/classic masonry facade with tall shuttered windows & balconies
  const [ec, ectx] = makeCanvas(512, 512);
  ectx.fillStyle = "#f1ece2";
  ectx.fillRect(0, 0, 512, 512);
  for (let y = 0; y < 512; y += 32) {
    ectx.fillStyle = "rgba(110,100,88,0.1)";
    ectx.fillRect(0, y, 512, 2);
  }
  for (let r = 0; r < 3; r++) {
    const wy = 24 + r * 168;
    // Stone cornice band
    ectx.fillStyle = "rgba(125,115,102,0.28)";
    ectx.fillRect(0, wy + 132, 512, 10);
    for (let c = 0; c < 4; c++) {
      const wx = 34 + c * 124;
      // Tall window + shutters
      ectx.fillStyle = "#6d7278";
      ectx.fillRect(wx - 12, wy, 10, 120);
      ectx.fillRect(wx + 66, wy, 10, 120);
      const wg = ectx.createLinearGradient(wx, wy, wx + 64, wy + 120);
      wg.addColorStop(0, "#354556");
      wg.addColorStop(1, "#222c38");
      ectx.fillStyle = wg;
      ectx.fillRect(wx, wy, 64, 120);
      ectx.fillStyle = "#ede9e0";
      ectx.fillRect(wx + 30, wy, 4, 120);
      ectx.fillRect(wx, wy + 40, 64, 3);
      ectx.fillRect(wx, wy + 80, 64, 3);
      // Wrought iron balcony guard rail
      ectx.fillStyle = "#2b3036";
      ectx.fillRect(wx - 6, wy + 92, 76, 4);
      for (let bx = wx - 4; bx < wx + 70; bx += 10) {
        ectx.fillRect(bx, wy + 92, 2, 28);
      }
    }
  }
  const wallFacadeEuropean = reg(configureTex(ec, 1, 1));

  // 11. Translucent iron fence (reja) with concrete low curb
  const [fc, fctx] = makeCanvas(256, 256);
  fctx.clearRect(0, 0, 256, 256);
  // Solid bottom plinth (24% height)
  fctx.fillStyle = "#a5a096";
  fctx.fillRect(0, 196, 256, 60);
  fctx.fillStyle = "rgba(0,0,0,0.22)";
  fctx.fillRect(0, 196, 256, 5);
  // Iron vertical bars & rails
  fctx.fillStyle = "#262d33";
  fctx.fillRect(0, 18, 256, 10);
  fctx.fillRect(0, 106, 256, 8);
  fctx.fillRect(0, 188, 256, 10);
  for (let x = 8; x < 256; x += 22) {
    fctx.fillRect(x, 4, 6, 194);
    // Pointed finial tip
    fctx.beginPath();
    fctx.moveTo(x - 2, 12);
    fctx.lineTo(x + 3, 0);
    fctx.lineTo(x + 8, 12);
    fctx.fill();
  }
  const fenceAlpha = reg(configureTex(fc, 1, 1));

  // 12. Masonry wall (pandereta / stucco block wall)
  const [mc, mctx] = makeCanvas(256, 256);
  const mr = seededRand(909);
  mctx.fillStyle = "#b5afa5";
  mctx.fillRect(0, 0, 256, 256);
  for (let y = 0; y < 256; y += 32) {
    const off = ((y / 32) % 2) * 32;
    for (let x = -32; x < 288; x += 64) {
      const v = 166 + Math.floor(mr() * 24);
      mctx.fillStyle = `rgb(${v},${v - 4},${v - 10})`;
      mctx.fillRect(x + off + 2, y + 2, 60, 28);
    }
  }
  // Top coping cap
  mctx.fillStyle = "#918b82";
  mctx.fillRect(0, 0, 256, 16);
  const masonryWall = reg(configureTex(mc, 1, 1));

  return {
    asphalt,
    sidewalk,
    grass,
    water,
    roofMetal,
    roofTile,
    roofSlate,
    wallFacadeHouse,
    wallFacadeCommercial,
    wallFacadeEuropean,
    fenceAlpha,
    masonryWall,
    dispose: () => all.forEach((t) => t.dispose()),
  };
}
