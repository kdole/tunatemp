interface Region {
  name: string;
  bbox: { lon_min: number; lat_min: number; lon_max: number; lat_max: number };
  home_port: { name: string; lon: number; lat: number };
}

declare const __REGION__: Region;
