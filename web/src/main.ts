import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
// MapLibre v6 loads its worker from a separate file. Vite won't bundle it unless we
// import it explicitly as an asset URL; without this the map stays blank.
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "./style.css";

maplibregl.setWorkerUrl(workerUrl);

const { bbox, home_port } = __REGION__;

// Placeholder base map; the real choice is a Phase 2 decision (see docs/data-sources.md §Base map).
const BASE_STYLE = "https://tiles.openfreemap.org/styles/positron";

const map = new maplibregl.Map({
  container: "map",
  style: BASE_STYLE,
  bounds: [
    [bbox.lon_min, bbox.lat_min],
    [bbox.lon_max, bbox.lat_max],
  ],
  fitBoundsOptions: { padding: 20 },
  attributionControl: { compact: true },
});

map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
map.addControl(new maplibregl.ScaleControl({ unit: "nautical" }), "bottom-left");

// Map state for the browser smoke test (scripts/smoke.mjs) and for debugging:
// <html data-map-state="loading|loaded|error">.
document.documentElement.dataset.mapState = "loading";
map.on("error", (e) => {
  document.documentElement.dataset.mapState = "error";
  console.error("map error:", e.error);
});

map.on("load", () => {
  map.addSource("region", {
    type: "geojson",
    data: {
      type: "Feature",
      properties: {},
      geometry: {
        type: "Polygon",
        coordinates: [
          [
            [bbox.lon_min, bbox.lat_min],
            [bbox.lon_max, bbox.lat_min],
            [bbox.lon_max, bbox.lat_max],
            [bbox.lon_min, bbox.lat_max],
            [bbox.lon_min, bbox.lat_min],
          ],
        ],
      },
    },
  });
  map.addLayer({
    id: "region-outline",
    type: "line",
    source: "region",
    paint: { "line-color": "#0b6e99", "line-width": 1.5, "line-dasharray": [2, 2] },
  });
  new maplibregl.Marker({ color: "#0b6e99" })
    .setLngLat([home_port.lon, home_port.lat])
    .setPopup(new maplibregl.Popup().setText(home_port.name))
    .addTo(map);
  if (document.documentElement.dataset.mapState !== "error") {
    document.documentElement.dataset.mapState = "loaded";
  }
});
