interface Region {
  name: string;
  bbox: { lon_min: number; lat_min: number; lon_max: number; lat_max: number };
  home_port: { name: string; lon: number; lat: number };
}

declare const __REGION__: Region;

interface Display {
  sst_range_f_by_month: [number, number][]; // Jan..Dec
  chl_range_mg_m3: [number, number];
}

declare const __DISPLAY__: Display;
