# Thermal-Analysis: Solar PV Aerial Thermography & Digital Twin

End-to-end solar photovoltaic thermographic inspection, radiometric temperature analysis, photogrammetric camera matching, CAD defect labeling, and WebGIS reporting.

---

## 1. Overview & Architecture

This repository unites two complementary layers of solar PV thermography:

1. **Processing & Inspection Engine (`src/pv_inspect`)**:
   - Automated anomaly detection across high-resolution thermal orthomosaics (`detect`).
   - Ground-truth CAD geometry parsing from PVcase DXF layouts (`cad`).
   - Photogrammetric projection linking anomalies to raw drone inspection frames (via Metashape MCP).
   - Radiometric temperature calibration from DJI Matrice 4T R-JPEG (APP3 / DJI Thermal SDK) (`measure`).
   - Standardized deliverable generation with 2-line header banners, 100% original RGB flight photos, and DXF defect hatching (`deliver`).
   - Operational guidelines and strict agent protocols in [docs/AGENT.md](docs/AGENT.md).

2. **WebGIS & Digital Twin Portal (`app/` - AutoThermo)**:
   - FastAPI backend and interactive browser interface (`app/static/index.html`).
   - Visualizes plant layout, strings, modules, and georeferenced thermal defects.
   - Designed according to the digital-twin specifications detailed in [docs/analisi_portale_webgis_termografico_fv.md](docs/analisi_portale_webgis_termografico_fv.md).

---

## 2. Directory Layout

```text
Thermal-Analysis/
├── docs/
│   ├── analisi_portale_webgis_termografico_fv.md   # WebGIS architecture & digital twin specification
│   ├── AGENT.md                                   # Operational inspection pipeline guide
│   └── THERMAL_ANALYZER_SPEC.md                   # Defect taxonomy & detection specifications
│
├── sites/                                         # Plant configuration profiles
│   └── mazara_a2a.json                            # Coordinates, paths, CAD layers, thresholds
│
├── src/
│   └── pv_inspect/                                # Production inspection pipeline
│       ├── __init__.py
│       ├── __main__.py                            # CLI: detect | add | measure | deliver
│       ├── cad.py                                 # CAD DXF table & panel geometry extraction
│       ├── detect.py                              # Orthomosaic relative anomaly detection
│       ├── thermal.py                             # Radiometric R-JPEG temperature extraction
│       └── deliver.py                             # Banner crops, RGB twins, and DXF hatches
│
├── app/                                           # AutoThermo WebGIS / Dashboard (FastAPI + Static UI)
│   ├── main.py                                    # API endpoints
│   ├── database.py                                # SQLite / PostGIS backend
│   └── static/index.html                          # Interactive plant map & defect viewer
│
├── legacy/                                        # Earlier DWF / single-photo prototypes
│   ├── dwf_tools/                                 # DWF/W3D decompression & extraction scripts
│   └── thermal_panel_analyzer.py                  # Standalone OpenCV single-image analyzer
│
├── requirements.txt                               # Python dependencies
└── README.md
```

---

## 3. Quickstart: Running the Inspection Pipeline

The easiest way is the **pipeline dashboard**: start the portal (section 4) and open `http://localhost:8000/inspect`.
It runs every step below from the browser for one area at a time (detect, review with previews, locate in Metashape,
measure, confirm with the review images, deliver, publish to the map) and shows each step's log. Only one step runs at a time.

The same steps from the command line, from the repository root with `PYTHONPATH=src`:

```bash
# 1. Detect candidate anomalies across an area orthomosaic
python -m pv_inspect detect --site sites/mazara_a2a.json --area "Lotto 5"

# 2. Review candidates in work/<area>/defects.csv and approve genuine defects

# 3. Find the thermal photo of each approved panel (runs Metashape headless, project opened read-only)
python -m pv_inspect cameras --site sites/mazara_a2a.json --area "Lotto 5"

# 4. Measure radiometric temperatures (°C)
python -m pv_inspect measure --site sites/mazara_a2a.json --area "Lotto 5"

# 5. Confirm defects after reviewing work/<area>/review/ previews

# 6. Deliver standardized banner thermal cards, original RGB photos, and DXF hatches
python -m pv_inspect deliver --site sites/mazara_a2a.json --area "Lotto 5"
```

---

## 4. Quickstart: Running the WebGIS Portal

The portal shows the plant from `sites/mazara_a2a.json` (set `SITE=<path>` for another site).

```bash
# Once per CAD revision: export every CAD panel as a WGS84 layer (writes portal.panels from the config)
PYTHONPATH=src python -m pv_inspect gis --site sites/mazara_a2a.json --dxf "<path to Sfondo principale.dxf>"

uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
Open `http://localhost:8000` for the map and `http://localhost:8000/inspect` for the pipeline dashboard. In **Campaigns** (or the dashboard's last step), create a campaign, select it, and click **Import pipeline results**. This loads `hotspots_summary.csv` from the first `output_dirs` folder in the config. Re-importing after a new `deliver` updates each panel in place instead of duplicating it. Each defect shows Tmax, reference temperature, ΔT, severity, the thermal card and the original RGB photo. The search box accepts panel, string or inverter IDs in any spelling.
