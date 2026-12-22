# Startup-Karte – Münster / NRW

Interactive map of real startups in North Rhine-Westphalia, built for the Venture Club Münster. Static page, no build step.

# VOR DEM ÄNDERN BITTE IMMER PULLEN, SONST WIRD DER PUSH GEBLOCKT

## Run locally

Unzip and double-click `index.html` (needs internet for map tiles, fonts and icons).

Or serve it: `python -m http.server 5173 --bind 127.0.0.1`, then open http://localhost:5173.

## Features

- Sector chips and map pins with [Lucide](https://lucide.dev/icons) icons (mapping in `SECTORS` in `app.js`)
- Overview shows one bubble per city with its name; clicking a city flies straight into it
- Smooth, continuous wheel/touchpad zoom (`WHEEL_SPEED`, `PINCH_SPEED` in `app.js`)
- Map style switch: Hell, Straßen, Gelände, Satellit (Esri mockup tiles)
- Fullscreen for map + list
- Filters: all, "Im Register" (Impressum names a register entry), "Neu" (found in the last 30 days)

## Files

- `index.html` – placeholder site chrome + the module (everything inside `section.sm`)
- `styles.css` – module styles (`.sm-*`)
- `app.js` – Leaflet map, clustering, filters, list ↔ map sync
- `data/startups.json` – startup data, written by the pipeline
- `data/startups.js` – same data as a script, so the page works from disk
- `pipeline/` – collects and verifies the data, see [pipeline/README.md](pipeline/README.md)
- `.github/workflows/update-data.yml` – builds the map every morning on GitHub (no AI)
- `deploy/azure/` – Claude agents on the VCM's Azure server at 07:00: find new startups and check existing ones, see [deploy/azure/README.md](deploy/azure/README.md)

## Going live

1. Ask the listed sources (e.g. STARTPLATZ) whether their directory may be shown this way.
2. Swap the Esri mockup tiles for a licensed production tile provider.
3. Push the folder to a GitHub repo so the daily data update runs.
