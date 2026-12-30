# Third-Party Notices & Open Data Attributions

RoyoTerra's source code is released under the **MIT License**. It integrates and
interoperates with open-source projects and open geospatial datasets under their
respective licenses:

## Open-Source Software & Patterns

- **VoxCity** (`https://github.com/kunifujiwara/VoxCity`, **MIT License**, © Kunihiko Fujiwara)
  - RoyoTerra adopts its anonymous-HTTPS Cloud Optimized GeoTIFF (COG) fetching
    patterns for Meta/WRI Canopy Height Maps V2 and Copernicus DEM GLO-30, as well
    as its quadkey/tile utilities design. An optional `voxcity` adapter is
    provided for environmental simulation interoperability.
- **Three.js** (**MIT License**), **Vite** (**MIT License**), **TypeScript** (**Apache-2.0**)
- **DuckDB** (**MIT License**), **Shapely** (**BSD-3-Clause**), **pyproj** (**MIT**),
  **rasterio** (**BSD-3-Clause**), **trimesh** (**MIT**), **mapbox-earcut** (**ISC**).

## Open Geospatial Datasets

When RoyoTerra builds a territory, it records the exact active sources and
licenses inside `scene.json -> sources[]`:

| Dataset | Role | License | Attribution |
|---|---|---|---|
| **OpenStreetMap** (Overpass API) | Streets, sidewalks, crossings, buildings, trees, barriers, POIs | ODbL 1.0 | © OpenStreetMap contributors |
| **Overture Maps Foundation** (`theme=buildings`) | Multi-source fused building footprints & heights (S3 GeoParquet) | ODbL 1.0 / CDLA-Permissive-2.0 | © Overture Maps Foundation, OSM, Microsoft, Google, Esri |
| **Microsoft Global ML Building Footprints** | Complementary building footprints (optional provider) | ODbL 1.0 | © Microsoft |
| **Meta / WRI High Resolution Canopy Height Maps V2** (`dinov3_global_chm_v2_ml3`) | ~1 m global tree canopy height model (AWS Open Data) | CC BY 4.0 | © Meta & World Resources Institute (WRI) |
| **Copernicus DEM GLO-30** (`s3://copernicus-dem-30m`) | 30 m global digital elevation model | Copernicus DEM Open License | © ESA, EU, DLR, Airbus |
| **AWS Open Data Terrain Tiles (Terrarium)** | Worldwide elevation PNG tiles (fast fallback/default) | Public Open Data (composite sources: SRTM, GMTED, ETOPO1, etc.) | Mapzen / AWS Open Data Terrain Tiles |
| **EOX Sentinel-2 Cloudless 2024** | Free cacheable satellite imagery layer | CC BY 4.0 | Contains modified Copernicus Sentinel data 2024, © EOX IT Services GmbH |
| **Esri World Imagery** *(optional, client-side live tiles only)* | High-res visual basemap toggle; **never bundled or redistributed** | Esri Master Agreement (attribution required) | Powered by Esri, Maxar, Earthstar Geographics, GIS User Community |
| **GlobalBuildingAtlas** *(opt-in only, disabled by default)* | LoD1 3D building heights & models | CC BY-NC 4.0 (LoD1/Height) / ODbL (Polygons) | © TU Munich / zhu-xlab |
| **Panoramax** | Federated open street-level imagery probe | CC BY-SA 4.0 / Etalab 2.0 | © Panoramax & contributors |
| **KartaView** | Open street-level imagery probe | CC BY-SA 4.0 | © Grab & KartaView contributors |
| **Mapillary** *(optional, requires `MAPILLARY_TOKEN`)* | Street-level imagery probe | CC BY-SA 4.0 | © Mapillary / Meta contributors |
| **SECTRA Gran Santiago 2012 (16 cm)** *(optional local GeoTIFF/ECW import)* | High-res Chilean aerial orthophoto | Public Chilean institutional dataset (SECTRA/MTT) | © SECTRA — Ministerio de Transportes y Telecomunicaciones, Chile |
