# Data Sources, Coverage & Licensing Matrix

This document records the **verified live status** (December 2026) of every open geospatial source evaluated for **RoyoTerra**, including our primary laboratory (**Barrio Llico, San Miguel, Santiago de Chile**) and our universality test (**Montmartre, Paris, France**).

## Active Default Stack (Zero Accounts / Zero API Keys)

| Layer | Provider | Format & Access | License | San Miguel (CL) | Montmartre (FR) |
|---|---|---|---|---|---|
| **Elevation (DEM)** | Copernicus DEM GLO-30 | Anonymous HTTPS COG (`/vsicurl/` HTTP Range) | Copernicus DEM Open License | ✅ 551.6–557.1 m (5.5 m relief) | ✅ 104.8–136.3 m (31.5 m relief) |
| **Elevation (Fallback)** | AWS Open Data Terrarium | Anonymous HTTPS PNG tiles (z=15) | Public Open Data | ✅ Verified live | ✅ Verified live |
| **Vectors & Semantics** | OpenStreetMap (Overpass API) | JSON with geometry, mirror failover | ODbL 1.0 | ✅ 837 elements (streets, 121+ trees, POIs, crossings, bus stops) | ✅ 3,095 elements |
| **Buildings (Fused)** | Overture Maps (`theme=buildings`) | STAC-indexed S3 GeoParquet via DuckDB | ODbL / CDLA-Permissive-2.0 | ✅ 327 footprints (0 height, 1 floor) | ✅ 197 footprints (13 height, 126 floors) |
| **Canopy Height (~1.2 m)** | Meta / WRI CHMv2 (`dinov3_global_chm_v2_ml3`) | Anonymous HTTPS COG (`/chm/{quadkey}.tif`) | CC BY 4.0 | ✅ Quadkey `2102310313.tif` (HTTP 200) | ✅ Quadkey `1202200110.tif` (HTTP 200) |
| **Aerial Imagery (Cached)** | EOX Sentinel-2 Cloudless 2024 | WMTS JPEG (legally cacheable) | CC BY 4.0 | ✅ Used (`aerial.jpg`) | ✅ Used (`aerial.jpg`) |
| **Aerial Imagery (Client Live)** | Esri World Imagery (z=18) | Browser-side live tiles only (never redistributed) | Esri Master Agreement (attribution) | ✅ Toggleable in viewer | ✅ Toggleable in viewer |

## Evaluated Optional / Complementary Sources

| Source | Status | License | Notes |
|---|---|---|---|
| **VoxCity (`kunifujiwara/VoxCity`)** | ✅ Patterns reused + optional adapter | MIT | RoyoTerra adopts its anonymous-HTTPS COG patterns (CHMv2, Copernicus DEM, quadkeys) without bundling heavy Jupyter/PyVista/GEE deps. Install `pip install "royoterra[voxcity]"` + `voxcity_recipe.json` for solar/SVF/GVI voxel simulations. |
| **Microsoft Global ML Building Footprints** | ✅ Manifest resolver included (`royoterra/providers/mbfp.py`) | ODbL 1.0 | Verified live 2026-07-24 release (`330` Chile quadkeys; Santiago quadkey `210231031`, `93.2 MB` compressed). Already fused inside Overture Maps `theme=buildings`, so direct download is opt-in. |
| **Google Open Buildings Temporal V1** | Documented (requires GEE auth) | CC BY 4.0 | 0.5 m raster / effective 4 m annual height (2016–2023). Not enabled by default to preserve zero-account reproducibility. |
| **GlobalBuildingAtlas (`zhu-xlab`)** | Documented (opt-in only) | CC BY-NC 4.0 (LoD1/Height), ODbL (Polygons) | Excluded from default commercial-friendly stack due to NonCommercial restriction on heights/LoD1. |
| **Panoramax** | ✅ Live token-free STAC probe | CC BY-SA 4.0 / Etalab 2.0 | Returns `0` photos in Barrio Llico as of Dec 2026; activates automatically wherever community coverage exists. |
| **KartaView** | ✅ Live token-free REST probe | CC BY-SA 4.0 | Note: use `api.kartaview.org` (`api.openstreetcam.org` has mismatched SSL cert). Returns `0` photos in Barrio Llico as of Dec 2026. |
| **Mapillary API v4** | ✅ Pluggable (`MAPILLARY_TOKEN`) | CC BY-SA 4.0 | Requires free developer access token. Disabled cleanly when unset. |
| **SECTRA Gran Santiago 2012 (16 cm)** | Documented local import | Public Chilean institutional dataset | Hosted as ECW blocks on Google Drive via `sectra.gob.cl`; cannot be fetched anonymously by direct tile URL. Users can convert target ECW block to GeoTIFF (`gdal_translate`) for progressive orthophoto upgrade. |
| **SAF Chile 2020 (8 cm)** | Verified commercial / restricted | Institutional commercial | Not freely redistributable; requires request/purchase via `saf.cl`. |
| **IDE Chile / MINVU / CIREN** | Documented complementary | Chilean public data | Useful for zoning (PRC San Miguel), municipal boundaries, and cadastre via WMS/WFS in progressive-fidelity phases. |
| **Open LiDAR (San Miguel)** | Not confirmed open | — | No open high-density airborne LiDAR confirmed for Barrio Llico as of Dec 2026. |

## Honest Provenance Ladder

Every building, tree, barrier, and street prop in a RoyoTerra scene carries a `provenance` tag:

1. **`real` (Emerald)** — Directly measured or mapped in authoritative/community data (e.g., OSM explicit `height`, OSM footprints, OSM mapped trees, OSM `barrier=fence|wall|gate`, Copernicus DEM terrain).
2. **`estimated` (Amber)** — Derived from ML/satellite models or floor counts (e.g., Overture fused height/floors, OSM `building:levels`, Meta/WRI CHMv2 1.2 m canopy heights).
3. **`inferred` (Coral)** — Deterministic procedural completion where no open measurement exists (e.g., footprint-area height priors, roof pitches, setback front fences/`rejas`, street lamps).
