interface Region {
  name: string;
  bbox: { lon_min: number; lat_min: number; lon_max: number; lat_max: number };
  home_port: { name: string; lon: number; lat: number };
}

declare const __REGION__: Region;

interface Display {
  sst_range_f: [number, number]; // Reset's fixed range
  chl_range_mg_m3: [number, number];
  ssh_range_cm: [number, number];
}

declare const __DISPLAY__: Display;
