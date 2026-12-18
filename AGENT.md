# AGENT.md — Solar PV Aerial Thermography & Visual Inspection Guide

> **Target Audience:** Any AI Agent, Autonomous Worker, or Human Engineer operating on this codebase.
> **Mission:** End-to-end solar PV thermographic inspection: hotspot detection, radiometric temperatures, photogrammetric camera matching, CAD defect labeling, and delivery of thermal crops paired with untouched original RGB photos.

---

## 1. Absolute Golden Rules (NEVER VIOLATE)

1. **Use the pipeline, do not write new scripts.**
   - Every task in this workflow is covered by `python -m pv_inspect ...` (Section 4) and the MCP tool `project_points_to_cameras`.
   - **Never** create one-off scripts in `scratch/` that hardcode paths, ortho georeference, defect lists, panel geometry or temperatures. If something is missing, fix it in `src/pv_inspect/` or in the site config (`sites/*.json`) so every future area benefits.
   - New site/area/flight = edit `sites/<site>.json` only.
2. **System Resource Limit (Anti-Freeze Rule):**
   - **Never run maximum processing threads or saturate RAM.** It will freeze the host system.
   - Process one area at a time. `detect` loads one ortho (~1.4 GB for Lotto 5); do not run several in parallel.
3. **RGB Visual Photos Must Be 100% Original:**
   - **NEVER draw boxes or markers on, crop, zoom or re-encode RGB photos.** `deliver` copies them byte-for-byte and verifies the size.
4. **Thermal Crop Banner & Formatting:**
   - Thermal crop around the defective panel, panel outlined in orange, hotspot circled (cell hotspot) or heated region boxed (substring / multi-cell) in red.
   - Standard 2-line header banner: **Line 1** Panel ID (`TX3-INV02-STR12-Panel25`), **Line 2** max temperature inside that panel (`Max Temp: 52.1 °C`).
5. **File Naming & Co-Location Convention (one canonical name, no aliases):**
   - Thermal and visual files live together in `guasti_panelli/` (local and network share).
   - `<original flight stem>_<PanelID>.jpg`, Panel ID always zero-padded:
     - Thermal: `DJI_20260930122542_0982_T_TX3-INV05-STR14-Panel01.jpg`
     - Visual: `DJI_20260930122542_0982_V_TX3-INV05-STR14-Panel01.jpg`
   - The legacy spelling (`TX3-INV5-String14-Panel01`) is kept in the CSV `Legacy_ID` column, not as extra files.
6. **Git Commit Rules:**
   - Never co-author yourself or any other bot/body in commit messages.
   - Never put em dashes (`—`) in commit messages.
   - Never push credentials, tokens, or secured client information.
   - Never use conventional commit tags such as `feat`, `fix`, `chore`, etc. Keep commit messages plain and descriptive.

---

## 2. Infrastructure & Directory Layout

```
c:\Users\user\Desktop\metashape-mcp-clean\
├── sites\mazara_a2a.json        # ALL site settings: paths, CAD layers, areas, thresholds
├── src\pv_inspect\              # The pipeline (detect / add / measure / deliver)
├── src\metashape_mcp\tools\inspection.py   # MCP tool project_points_to_cameras
├── work\<area>\                 # Per-area state: defects.csv (review sheet), points.json, cameras.json, previews\
├── guasti_panelli\              # Deliverables (also mirrored to the network share)
│   └── hotspots_summary.csv     # Master registry of all delivered defects
└── AGENT.md                     # This manual
```

### DXF File Paths
- **Master Input DXF:**  
  `\\S01\get\2025.01 Mazara 01 A2A\05 - Thermography\TERMOGRAFIE VOLO\2 Sfondo\Sfondo principale.dxf`  
  *(Never modify the master DXF directly)*
- **Output Annotated DXF (`dxf_out`):**  
  `\\S01\get\2025.01 Mazara 01 A2A\05 - Thermography\TERMOGRAFIE VOLO\2 Sfondo\Sfondo principale_hotspots.dxf`  
  *(Defective panels hatched in orange on layer `HOTSPOTS_TERMOGRAFIA`)*
- Local working copy: `Sfondo principale_hotspots.dxf` (in repo root)

All network share paths (DXF master, delivery folder, `.psx` projects, raw flights) are configured in `sites/mazara_a2a.json`.  
Raw flights: visual `DJI_..._V.JPG` in the flight folder root, radiometric thermal `DJI_..._T.JPG` in `termocamera/`. Frames pair by **sequence number** (`_0236_`); timestamps can differ by 1 s.

**Camera:** DJI Matrice 4T (R-JPEG thermal, 1280×1024 image, 640×512 radiometric array). Temperatures come from the **DJI Thermal SDK** (`dji_irp.exe`) when its config path exists; otherwise from the raw APP3 array (`raw / 64 − 273.15`, no emissivity/distance correction). The method used is recorded per defect in `temp_method`.

---

## 3. Coordinate Systems & Heights

- CAD & output coordinates: WGS 84 / UTM 33N (`EPSG::32633`), meters. DXF coordinates are already UTM.
- Metashape chunks: WGS 84 geographic with **ellipsoidal** heights. At Mazara the geoid is ~43 m above the ellipsoid: ground is ~91.5 m orthometric = **~134.5 m ellipsoidal**. Never project with 91.5.
- `project_points_to_cameras` reads ground height from the chunk mesh (or tie points), so no Z is needed. Only pass `fallback_z` (ellipsoidal) if it reports no surface.
- Panel geometry comes from the CAD: tracker blocks `1P25/1P50/1P75` (25 modules per string), string labels on layer `PVcase Stringing Numbers`. Each string = the 25-module section its label sits on; panels are numbered 1-25 **north to south**.

---

## 4. Workflow for a New Area / New Flight

All commands run from the repo root with `PYTHONPATH=src` and the venv Python (`.venv\Scripts\python.exe`).

**0. Prepare** — Export the thermal orthomosaic (UTM 33N, with `.tfw` world file) via MCP `export_orthomosaic`, and add the area to `sites/mazara_a2a.json` (`ortho`, `thermal_psx`).

**1. Detect candidates**
```
python -m pv_inspect detect --site sites/mazara_a2a.json --area "Lotto 5"
```
Writes `work/lotto-5/defects.csv` (sorted strongest first) and `previews/NNN_<PanelID>.jpg` (target panel orange, neighbours numbered, peak circled). Re-running keeps earlier review decisions.

**2. Human review** — Open `defects.csv` in Excel with the previews:
- Put `y` in `approve` for real defects; fix `type` if the guess is wrong.
- Rows with `note = CHECK: ...` have the hotspot within 15 cm of a panel border: confirm the panel number in the preview before approving.
- Missed defect: `python -m pv_inspect add --site ... --area ... TX3-INV12-STR10-Panel14 [--type "Cell hotspot"]` (any ID spelling).

**3. Find the thermal photos**
```
python -m pv_inspect cameras --site sites/mazara_a2a.json --area "Lotto 5"
```
Runs Metashape headless (`metashape` path in the config) on `thermal_psx`, opened read-only, for the approved rows only, and merges the result into `work/<area>/cameras.json`. Report any IDs it lists as not covered to the user. The MCP tool `project_points_to_cameras` does the same from an agent session.

All steps are also available in the browser at `http://localhost:8000/inspect` (pipeline dashboard), one step at a time.

**4. Measure temperatures**
```
python -m pv_inspect measure --site sites/mazara_a2a.json --area "Lotto 5"
```
Runs the DJI SDK on each approved photo. Max = hottest pixel **inside the panel outline** (not the whole frame). Reference = median of the same panel. Fills `max_c`, `ref_c`, `delta_c`, `severity`, finds the RGB twin, and writes `work/<area>/review/<PanelID>.jpg` (final thermal crop + matched RGB photo).

**5. User confirmation (mandatory, agents must stop here and ask)** — Show the user the review images and printed temperatures. The user puts `y` in `confirm` for true defects; anything else is treated as a false positive and is not delivered. Never fill `confirm` yourself.

**6. Deliver** (only `confirm = y` rows)
```
python -m pv_inspect deliver --site sites/mazara_a2a.json --area "Lotto 5"
```
Writes banner thermal crops and byte-identical RGB originals to every `output_dirs` entry (copies size-verified), upserts `hotspots_summary.csv` by `Panel_ID`, and hatches the panels on layer `HOTSPOTS_TERMOGRAFIA` of `dxf_out` (never the master DXF; re-runs replace, not duplicate).

---

## 5. Manifest (`hotspots_summary.csv`)

```csv
Area,Panel_ID,Legacy_ID,Severity,Max_Temp_C,Ambient_Temp_C,Delta_T_C,Thermal_Photo,Visual_Photo,Raw_T_Filename,Raw_V_Filename,UTM_X,UTM_Y,Defect_Type
```
- `Ambient_Temp_C` = reference temperature (median of the defective panel), so `Delta_T_C` is the anomaly over the healthy module.
- `Severity` from ΔT classes in the config (`severity_c`); `Defect_Type` from detection or the reviewer.

---

## 6. Defect Classification Guide

1. **Substring Heating (Bypass Diode Failure):** continuous band across the module, one third of its width. Example: `TX3-INV02-STR07-Panel04`. Marked as a red box over the heated band.
2. **Cell Hotspot:** localized heat on a single cell. Examples: `TX3-INV10-STR04-Panel02`, `TX3-INV08-STR10-Panel01`. Marked with a red circle.
3. **Multi-Cell / Busbar Overheating:** several adjacent cells or the junction box. Example: `TX3-INV05-STR14-Panel01` (94.6 °C, ΔT +56.8). Usually Critical.

The type in `defects.csv` is a guess from hot-pixel spread; the reviewer has the final word.

---

## 7. Troubleshooting

| Issue | Cause | Fix |
| :--- | :--- | :--- |
| Too many / too few candidates | Different palette span or weather | Tune `detect` thresholds in the config (palette levels above the string median). Document the change in `_comment`. |
| Warm ground flagged at tracker ends | Ground bleed past the table | `table_end_inset_m` (default 0.5 m) |
| Panel number doubtful | CAD vs ortho offset up to ~0.5 m | Rows marked `CHECK`; verify in the preview |
| `dji_irp failed` | SDK path/version or argument names | Check `thermal.dji_irp` and `dji_irp_args` in the config; the SDK caps `--distance` at 25 |
| `no RGB twin found` | Visual frame missing in the flight folder | Delivered with `Visual_Photo = N/A`; check the flight copy |
| ID mismatch `INV2` vs `INV02` | Legacy spelling | All commands accept any spelling; outputs always use `TX3-INV02-STR07-Panel04` |
