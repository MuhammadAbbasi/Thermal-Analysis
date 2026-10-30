# Summary of Conversation, Technical Decisions, and Project Status

This document provides a concise summary of the discussions, architectural decisions, technical resolutions, and repository restructuring completed during this session. It serves as the primary onboarding reference as work shifts from `metashape-mcp-clean` to `Thermal-Analysis`.

---

## 1. Context & Core Objectives

The mission is an automated, end-to-end solar PV aerial thermography inspection pipeline for the **Mazara 01 A2A** solar plant (and future sites):
1. **Photogrammetric & Radiometric Drone Flights:** Process high-resolution DJI Matrice 4T thermal (`_T.JPG`) and visual (`_V.JPG`) imagery.
2. **CAD Ground Truth (PVcase DXF):** Ingest layout geometry (`Sfondo principale.dxf`), tracker tables (`1P25`, `1P50`, `1P75`), and string polylines.
3. **Defect Detection on Orthomosaic:** Identify candidate thermal hotspots on ortho imagery.
4. **Camera Ray Projection:** Metashape 3D ray casting to find the sharpest, most nadir raw camera frames.
5. **Interactive Review Loop (Human-in-the-Loop):** Generate preview crops so the user confirms whether detected candidates are true positives or false positives before final delivery.
6. **Radiometric Temperature Measurement:** Measure absolute temperature and $\Delta T$ relative to healthy panel baseline.
7. **Deliverables:**
   - 2-line header banner thermal crops (`old_name_<PanelID>.jpg`).
   - 100% original, uncropped, full-resolution RGB photos (`4032x3024`) without zoom or boxes.
   - Hatching of defective modules in CAD DXF (`Sfondo principale_hotspots.dxf` on layer `HOTSPOTS_TERMOGRAFIA`).
   - Synchronized master CSV manifest (`hotspots_summary.csv`).
8. **Digital Twin / WebGIS:** Interactive portal integrating CAD, orthophoto, defect markers, and drone inspection twins (as detailed in `docs/analisi_portale_webgis_termografico_fv.md`).

---

## 2. Key Discussions & Decisions

### A. The End-to-End Workflow & Human Confirmation
The user clarified the intended architecture:
> *"Code checks the hotspots in final orthophoto, finds the location of that panel, finds the pictures (thermal and RGB), locates the box the issue, labels the image, saves them in another folder, updates the dxf, asks user for confirmation about the pictures it has selected are true or false positive."*

This workflow is codified into the modular `pv_inspect` pipeline in `Thermal-Analysis`:
- `detect`: Identifies hotspots on orthophoto, extracts UTM coordinates, maps to panel ID.
- `review`: Generates candidate preview crops (`work/<area>/review/`) for user confirmation.
- `measure`: Computes radiometric temperatures ($T_{max}$, $T_{healthy}$, $\Delta T$).
- `deliver`: Saves final banner thermal crops and pristine RGB photos to `guasti_panelli/`, updates DXF hatches, and records to `hotspots_summary.csv`.

### B. Resolution of the Other Agent's Geometry Calculation
- **The Issue:** Another agent miscalculated panel indices on tracker tables because tracker blocks (`1P75`, `1P50`, `1P25`) can be rotated $0^\circ$ or $180^\circ$ in AutoCAD/PVcase. Using block-local coordinates caused inverted panel indexing on upside-down tracker blocks.
- **The Ground Truth:** String numbering strictly runs **North-to-South**.
- **The Fix:** Panel geometry is resolved by transforming block sub-entities into absolute world UTM coordinates and sorting module edges strictly by UTM Northing ($Y$ descending). This guarantees correct physical panel identification regardless of block rotation or DXF entity orientation.

### C. Temperature Extraction & DJI SDK Fallback
- `dji_irp.exe` (DJI Thermal SDK) was not found on the local system path.
- To prevent pipeline blocking, `src/pv_inspect/thermal.py` implements a dual-engine radiometric reader:
  1. Primary: Calls `dji_irp.exe` if configured in `sites/*.json`.
  2. Fallback: Direct pure-Python extraction of the raw 16-bit radiometric raster from JPEG APP3 segment (`0xFFE3`):
     $$\text{Temp }(^\circ\text{C}) = \frac{\text{raw\_uint16}}{64.0} - 273.15$$
  This allows fully autonomous local radiometric processing without external executable dependencies.

### D. Repository Split & Organization
We resolved the roles between the two repositories:

1. **`metashape-MCP` (`c:\Users\user\Desktop\metashape-mcp-clean`)**:
   - Scope: Generic Model Context Protocol (MCP) server for Agisoft Metashape Professional.
   - Preserves: `src/metashape_mcp/tools/inspection.py` (`project_points_to_cameras`), `mcp_compat.py`.
   - Cleaned: `.gitignore` configured to ignore site-specific scratch files, `guasti_panelli/`, `work/`, and DXF drawings.

2. **`Thermal-Analysis` (`c:\Users\user\Desktop\Thermal-Analysis`)**:
   - Scope: Dedicated domain-specific solar PV inspection, thermal analysis engine, and WebGIS digital twin portal.
   - Synchronized with GitHub: `https://github.com/MuhammadAbbasi/Thermal-Analysis.git`.
   - Reorganized directory structure:
     - `src/pv_inspect/`: Modular Python CLI package (`cad.py`, `detect.py`, `thermal.py`, `deliver.py`, `__main__.py`).
     - `sites/`: Site configurations (`mazara_a2a.json`).
     - `docs/`: `AGENT.md`, `analisi_portale_webgis_termografico_fv.md` (WebGIS spec), `THERMAL_ANALYZER_SPEC.md`, `conversation.md`.
     - `app/`: AutoThermo FastAPI web application & interactive WebGIS UI (`app/static/index.html`).
     - `legacy/`: Preserved and archived legacy DWF parsers and XML tools.
     - `weights/`: Directory for defect detection model weights.

3. **VCOM Data Extractor (`\\s01\...`)**:
   - Browser automation script downloading inverter and string metrics from Meteocontrol VCOM. Maintained as an independent utility.

---

## 3. Strict Operating Rules (from `AGENT.md`)

1. **Anti-Freeze / Resource Throttling:** Never max out CPU threads or RAM. Keep system responsive. Process one area or batch at a time.
2. **RGB Visual Rule:** Keep visual inspection photos (`_V.JPG`) **100% original, uncropped, full resolution (4032 × 3024)**, without zoom, bounding boxes, or annotations.
3. **Thermal Crop Banner:** 2-line dark banner on top of the thermal crop:
   - Line 1: Panel ID (`TX3-INV12-STR10-Panel14`)
   - Line 2: Highest temperature (`Max Temp: 52.1 °C`)
4. **Naming Convention:** `old_name_<PanelID>.jpg` (e.g., `DJI_..._0405_T_TX3-INV12-STR10-Panel14.jpg`).
5. **CAD DXF Protocol:** Master DXF (`Sfondo principale.dxf`) is strictly read-only. Defect hatches are written exclusively to `Sfondo principale_hotspots.dxf` on layer `HOTSPOTS_TERMOGRAFIA`.
6. **Git Commit Rules:**
   - Never co-author yourself or anyone.
   - Never put em dashes (`—`) in commit messages.
   - Never use conventional commit tags (`feat:`, `fix:`, `chore:`, etc.).
   - Never commit credentials or secure information.

---

## 4. Work Completed in Area 6

All 3 confirmed anomalies in Area 6 were resolved and delivered:
- **TX3-INV12-STR10-Panel14**: Matched to `DJI_..._0405_T.JPG` / `_0405_V.JPG` (Max: **52.1 °C**, $\Delta T$: **+14.6 °C**).
- **TX3-INV12-STR11-Panel21**: Matched to `DJI_..._0381_T.JPG` / `_0381_V.JPG` (Max: **51.8 °C**, $\Delta T$: **+14.3 °C**).
- **TX3-INV12-STR21-Panel18**: Matched to `DJI_..._0055_T.JPG` / `_0055_V.JPG` (Max: **50.9 °C**, $\Delta T$: **+13.4 °C**).
- Deliverables placed in:
  - Local: `guasti_panelli\`
  - Network: `\\S01\get\2025.01 Mazara 01 A2A\05 - Thermography\TERMOGRAFIE VOLO\2 Sfondo\2026 10\guasti_panelli\`
  - Updated `hotspots_summary.csv` (19 total defects: 16 from Lotto 5 + 3 from Area 6).

---

## 5. Quick Reference: Running in `Thermal-Analysis`

When opening `c:\Users\user\Desktop\Thermal-Analysis`:

```bash
# Set Python path (PowerShell)
$env:PYTHONPATH = "src"

# 1. Run defect detection on an orthomosaic
python -m pv_inspect detect --site sites/mazara_a2a.json --area "Area 6"

# 2. Review candidates in work/<area>/review/ to confirm true positives

# 3. Project points to cameras via Metashape MCP (or project_points_to_cameras tool)

# 4. Measure temperatures
python -m pv_inspect measure --site sites/mazara_a2a.json --area "Area 6"

# 5. Deliver final banner thermal crops, original RGB photos, and DXF hatches
python -m pv_inspect deliver --site sites/mazara_a2a.json --area "Area 6"

# 6. Launch the WebGIS Digital Twin interface
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
