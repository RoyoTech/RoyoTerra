export type ProvenanceLevel = "real" | "estimated" | "inferred";
export type NavMode = "walk" | "fly" | "orbit";
export type BasemapMode = "vector" | "eox" | "esri";

export interface BBox {
  south: number;
  west: number;
  north: number;
  east: number;
}

export interface SourceAttribution {
  id: string;
  name: string;
  role: string;
  license: string;
  attribution: string;
  url: string;
  status: "used" | "empty" | "skipped" | "error";
  feature_count: number;
  resolution?: string | null;
  notes?: string | null;
}

export interface SceneManifest {
  schema_version: string;
  engine: string;
  engine_version: string;
  generated_at: string;
  build_seconds: number;
  id: string;
  name: string;
  description: string;
  region: string;
  country_code: string;
  architectural_profile: string;
  axes: string;
  bbox: BBox;
  origin_wgs84: {
    lat: number;
    lon: number;
    min_elev_m: number;
  };
  default_time_hour: number;
  local_utc_offset: number;
  spawn: {
    east: number;
    north: number;
    ground_y: number;
    heading_deg: number;
    mode: NavMode;
  };
  focus_corners_local: [number, number][];
  files: {
    terrain: string;
    world: string;
    buildings_geojson: string;
    streetview: string;
    glb: string | null;
    aerial: string | null;
    voxcity_recipe: string;
  };
  aerial: {
    available: boolean;
    file: string | null;
    source_id?: string;
    license?: string;
    attribution?: string;
  };
  glb: {
    file: string;
    bytes: number;
    geometries: number;
  } | null;
  streetview_summary: {
    total_images: number;
    providers: Record<string, { status: string; count?: number }>;
  };
  stats: {
    buildings_total: number;
    buildings_provenance: Record<ProvenanceLevel, number>;
    buildings_by_height_source: Record<string, number>;
    buildings_by_footprint_source: Record<string, number>;
    roads_total: number;
    trees_total: number;
    trees_provenance: Record<ProvenanceLevel, number>;
    barriers_total: number;
    barriers_provenance: Record<ProvenanceLevel, number>;
    areas_total: number;
    props_total: number;
    terrain_relief_m: number;
    area_width_m: number;
    area_depth_m: number;
  };
  sources: SourceAttribution[];
}

export interface TerrainData {
  width_m: number;
  depth_m: number;
  cols: number;
  rows: number;
  min_elev_m: number;
  max_elev_m: number;
  relief_m: number;
  source_id: string;
  provenance: ProvenanceLevel;
  heights: number[][];
}

export interface BuildingFeature {
  id: string;
  name: string;
  type: string;
  footprint_source: string;
  height_m: number;
  height_source: string;
  levels: number;
  roof_shape: string;
  roof_provenance: ProvenanceLevel;
  wall_color: string;
  roof_color: string;
  area_m2: number;
  centroid: [number, number];
  base_y: number;
  skirt_m: number;
  provenance: ProvenanceLevel;
  polygon: [number, number][];
  holes: [number, number][][];
  overture_datasets: string[];
}

export interface RoadFeature {
  id: string;
  name: string;
  highway: string;
  width_m: number;
  sidewalk_width_m: number;
  lanes: number;
  oneway: boolean;
  surface: string;
  provenance: ProvenanceLevel;
  points: [number, number, number][];
}

export interface BarrierFeature {
  id: string;
  kind: "wall" | "fence" | "hedge";
  height_m: number;
  provenance: ProvenanceLevel;
  source: string;
  points: [number, number, number][];
}

export interface TreeFeature {
  id: string;
  east: number;
  north: number;
  ground_y: number;
  height_m: number;
  crown_radius_m: number;
  trunk_radius_m: number;
  species: string;
  provenance: ProvenanceLevel;
  source: string;
  variant: number;
}

export interface AreaFeature {
  id: string;
  kind: string;
  name: string;
  ground_y: number;
  polygon: [number, number][];
  provenance: ProvenanceLevel;
}

export interface PropFeature {
  id: string;
  kind: string;
  east: number;
  north: number;
  ground_y: number;
  heading_rad?: number;
  width_m?: number;
  name: string;
  provenance: ProvenanceLevel;
}

export interface WorldData {
  buildings: BuildingFeature[];
  roads: RoadFeature[];
  barriers: BarrierFeature[];
  trees: TreeFeature[];
  areas: AreaFeature[];
  props: PropFeature[];
}

export interface SceneIndexEntry {
  id: string;
  name: string;
  region: string;
  path: string;
}

export interface InspectPayload {
  title: string;
  provenance: ProvenanceLevel;
  fields: [string, string][];
}
