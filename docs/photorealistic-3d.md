# Photorealistic 3D Tiles Setup (Optional, BYO Key)

RoyoTerra works **100% free with zero API keys** using open geospatial data (Copernicus DEM, OpenStreetMap, Overture Maps, Meta/WRI CHMv2, EOX Sentinel-2, and live Esri World Imagery).

When you want **full photorealistic 3D geometry** — real roofs, real building heights, real facades, real street trees, and real neighborhood silhouettes (covering **Santiago / San Miguel**, **Paris**, and 2,500+ cities worldwide) — you can optionally stream **Google Photorealistic 3D Tiles** directly into your browser using **your own free-tier API key**.

> **Privacy & Licensing:** Your API key is **never sent to RoyoTerra** and **never committed to Git**. It stays strictly in your browser's `localStorage` and streams directly from Google's servers under Google Maps Platform's terms (tiles are never cached offline or redistributed).

---

## 2-Minute Setup

1. Open [Google Cloud Console](https://console.cloud.google.com/) and select or create a project.
2. Enable the **Map Tiles API** (`APIs & Services → Library → Map Tiles API → Enable`).
3. Create an API key (`APIs & Services → Credentials → Create Credentials → API key`).
4. **Recommended security restrictions:**
   - **API restrictions:** restrict the key strictly to **Map Tiles API**.
   - **Application restrictions (Websites):** add:
     - `https://royotech.github.io/*`
     - `http://127.0.0.1:5173/*` *(optional, for local dev)*
5. Open [https://royotech.github.io/RoyoTerra/](https://royotech.github.io/RoyoTerra/), open **Controls → Photorealistic 3D Tiles (BYO Key)**, paste your key, and click **Load**.

## What RoyoTerra Adds on Top of Google 3D Tiles

- **Exact geographic alignment:** `ReorientationPlugin` rotated 180° around `+Y` to match RoyoTerra's `+X=East, +Y=Up, +Z=South` local ENU frame.
- **Automatic geoid grounding:** downward raycast aligns the WGS84 ellipsoid mesh automatically to the local street datum (canceling geoid undulation in Santiago, Paris, or anywhere else).
- **Fine vertical tuning:** `3D Tiles Y Offset` slider (`±25 m`).
- **Unified navigation:** keep using **Walk (`WASD`)**, **Fly (`F`)**, **Orbit (`O`)**, **Street Signs**, **Lab Perimeter**, and **2D Minimap** seamlessly over the real photorealistic mesh!
