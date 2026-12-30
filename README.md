# RoyoTerra

> **The real world, reconstructed digitally.**  
> Universal open-source engine for automatic generation of 3D, georeferenced, physically navigable digital twins from free and legally reusable open geospatial data.

**Live Interactive 3D Explorer:** [https://royotech.github.io/RoyoTerra/](https://royotech.github.io/RoyoTerra/) *(San Miguel, Santiago & Montmartre, Paris — walk, fly, inspect provenance, export GLB)*

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-3776AB.svg)](pyproject.toml)
[![Three.js](https://img.shields.io/badge/viewer-Three.js%20%2B%20TypeScript-0ea5e9.svg)](viewer/)

Give RoyoTerra **any territory on Earth** (a preset, a bounding box, or a place name) and it automatically fetches, fuses, tracks provenance for, exports (`glTF 2.0` + GeoJSON + JSON), and launches a **walkable and flyable 3D digital twin** — with raised sidewalks, zebra crossings, translucent metal fences (*rejas*), masonry walls, real tree canopy heights, dynamic sun angles from actual latitude/longitude, and physical collision detection.

---

## Live Validation Laboratories

| Territory | Coordinates / Relief | Purpose |
|---|---|---|
| **San Miguel — Barrio Llico (4 Manzanas)**, Santiago, Chile | `-33.5044, -70.6480` · 5.5 m relief | Primary validation lab bounded by **Frankfort, Llico, Avenida Departamental, and San Francisco** |
| **Montmartre — Place du Tertre**, Paris, France | `48.8866, 2.3414` · 31.5 m relief | Universality proof: opposite hemisphere, steep DEM topography, rich Overture/OSM heights, zero code changes |

![San Miguel Aerial Overview](docs/images/san_miguel_aerial.png)
![San Miguel Street-Level Walk](docs/images/san_miguel_street.png)
![San Miguel Provenance Overlay](docs/images/san_miguel_provenance.png)
![Montmartre Paris Aerial](docs/images/montmartre_aerial.png)

---

## Key Capabilities

- **Zero Accounts, Zero API Keys**: Fetches public open datasets over anonymous HTTPS:
  - **Copernicus DEM GLO-30** (30 m COG, HTTP Range window reads) with **AWS Terrarium** fallback
  - **OpenStreetMap** (Overpass API with mirror failover & local cache)
  - **Overture Maps** (`theme=buildings`, STAC-indexed GeoParquet via DuckDB — queries 1–2 exact shards in seconds)
  - **Meta / WRI High Resolution Canopy Height Maps V2** (`dinov3_global_chm_v2_ml3`, ~1.2 m/px COG, CC BY 4.0)
  - **EOX Sentinel-2 Cloudless 2024** (CC BY 4.0 cacheable aerial layer) + optional client-side live **Esri World Imagery** toggle
  - **Panoramax / KartaView / Mapillary** pluggable street-level imagery availability probes
- **Explicit Data Provenance (Honesty by Design)**: Every building, tree, fence, wall, and prop is labeled:
  - 🟢 **REAL** — directly measured/mapped (OSM footprints, explicit heights, barriers, DEM)
  - 🟡 **ESTIMATED** — satellite/ML models or floor counts (Overture heights/floors, Meta CHMv2 canopy heights)
  - 🔴 **INFERRED** — deterministic procedural completion (fallback height priors, roof pitches, setback *rejas*, street lamps)
- **Physically Navigable 3D Explorer (`viewer/`)**:
  - **Walk mode (`WASD` + mouse look + `Shift` sprint + `Space` jump)** with gravity, raised sidewalk curb step-up, and solid collision against buildings, fences/*rejas*, walls, tree trunks, and poles.
  - **Fly mode (`F`)** and **Orbit overview (`O`)**.
  - **Provenance Overlay (`P`)**, click-to-inspect entity drawer, real-latitude solar time slider, live 2D minimap, basemap switcher, and one-click **`city.glb` export**.
- **Photorealistic 3D Tiles (Optional BYO Key)**:
  - Open **Controls → Photorealistic 3D Tiles (BYO Key)** to stream **Google Photorealistic 3D Tiles** (`3d-tiles-renderer`, Draco-decoded) directly inside your browser using your own free-tier API key — aligned to RoyoTerra's local ENU frame with automatic downward raycast geoid grounding, street signs, lab perimeter, minimap, and Walk/Fly/Orbit. Setup guide: [docs/photorealistic-3d.md](docs/photorealistic-3d.md).
- **Adaptive, Interoperable Architecture (ACA)**:
  - Pluggable Python providers (`royoterra/providers/`) cleanly decoupled from the local-ENU fusion engine (`royoterra/fusion/`) and Three.js viewer (`viewer/`).
  - Exports standard **glTF 2.0 (`city.glb`)** (opens in Blender, Godot, Unity, Unreal), **GeoJSON**, and an optional **VoxCity (MIT)** interoperability recipe (`voxcity_recipe.json`).

---

## Quick Start

### 1. Generate any territory (Python 3.10+)

```bash
git clone https://github.com/RoyoTech/RoyoTerra.git
cd RoyoTerra

# Install with uv (or standard pip)
uv venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
uv pip install -e ".[dev]"

# Build the San Miguel 4-block lab (uses zero API keys)
royoterra build --preset san_miguel_4manzanas

# Build the second validation territory (Montmartre, Paris)
royoterra build --preset montmartre_paris

# Build ANY place on Earth without touching a line of code!
royoterra build --place "Plaza Mayor, Madrid, Spain" --radius 180
royoterra build --bbox -33.50555,-70.64960,-33.50330,-70.64635 --id my_block --name "My Block"

# Inspect provenance & active sources
royoterra inspect viewer/public/scenes/san_miguel_4manzanas
```

### 2. Explore in 3D (Node.js 18+)

```bash
cd viewer
npm install
npm run dev
```

Open the printed localhost URL in any modern browser. Switch territories from the top dropdown, walk on sidewalks, cross streets, bump into *rejas* and walls, toggle **Provenance Map (`P`)**, fly freely (`F`), or click **Export GLB**.

---

## Architecture

```text
RoyoTerra/
├── royoterra/
│   ├── models.py              # Typed contracts: BBox, TerrainGrid, SceneConfig, SourceAttribution
│   ├── geo.py                 # Local AEQD metric projector (any continent) + quadkeys
│   ├── pipeline.py            # End-to-end orchestrator & self-describing scene packager
│   ├── cli.py                 # `royoterra build | list-presets | inspect`
│   ├── providers/             # ACA pluggable open-data providers
│   │   ├── elevation.py       # Copernicus DEM GLO-30 COG + AWS Terrarium + flat
│   │   ├── osm.py             # Overpass API (failover + disk cache)
│   │   ├── overture.py        # STAC-pruned S3 GeoParquet via DuckDB
│   │   ├── canopy.py          # Meta/WRI CHMv2 (~1.2 m/px COG) peak & height sampler
│   │   ├── aerial.py          # EOX Sentinel-2 Cloudless 2024 (CC BY 4.0)
│   │   ├── streetview.py      # Panoramax / KartaView / Mapillary probes
│   │   └── mbfp.py            # Microsoft ML Building Footprints manifest resolver
│   ├── fusion/engine.py       # IoU dedup, height provenance ladder, setbacks/rejas, CHMv2 fusion
│   └── exporters/
│       ├── glb.py             # Binary glTF 2.0 exporter (trimesh + mapbox-earcut)
│       └── voxcity_adapter.py # Optional VoxCity (MIT) recipe & runtime hook
├── viewer/                    # Three.js + TypeScript + Vite walkable/flyable 3D explorer
│   └── src/
│       ├── physics/           # Exact polygon/segment/cylinder collider + curb step-up
│       ├── scene/             # Solar position + procedural world builder + basemaps
│       ├── textures/          # Procedural PBR canvas textures (facades, roofs, rejas, asphalt)
│       └── main.ts            # Walk/Fly/Orbit controller, HUD, minimap, inspector
├── presets/                   # San Miguel (4 blocks) + Montmartre (Paris)
├── tests/                     # Unit tests (geometry, dedup, provenance, GLB)
├── scripts/verify_viewer.py   # Headless Playwright visual + collision verification
└── docs/                      # Data source matrix, screenshots & verification report
```

---

## Testing & Verification

```bash
pytest                          # Unit tests (projection, quadkeys, IoU fusion, provenance, GLB)
ruff check royoterra tests      # Python lint check
cd viewer && npm run build      # TypeScript strict check + production bundle
python scripts/verify_viewer.py # Playwright headless WebGL + collision + screenshot suite
```

See [docs/data-sources.md](docs/data-sources.md) for the complete verified dataset & licensing matrix, and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for attributions (including **VoxCity**, MIT).

---

## Progressive Fidelity Roadmap

- Optional local GeoTIFF orthophoto ingest (e.g., SECTRA Gran Santiago 2012 16 cm ECW → GeoTIFF)
- Automatic Mapillary / Panoramax facade color sampling & street-view texture projection
- Optional Open LiDAR / point-cloud ingestion when open data exists for a territory
- Server-side batch generation & tile streaming for district/city scale (e.g., Ryzen 9 / 128 GB RAM worker nodes) without adding any private infrastructure dependency

---

## License

Code: **MIT License** — © 2026 Angel Royo / RoyoTech.  
Geospatial datasets retain their respective open licenses (ODbL 1.0, CC BY 4.0, Copernicus DEM Open License, CC BY-SA 4.0).
