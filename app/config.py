import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))  # the portal reuses the pv_inspect pipeline package

# Plant shown by the portal: same site config as the pipeline (SITE env var overrides).
SITE_PATH = os.path.abspath(os.environ.get("SITE", os.path.join(ROOT, "sites", "mazara_a2a.json")))
SITE = json.load(open(SITE_PATH, encoding="utf-8"))


def site_path(p: str) -> str:
    """Config paths are relative to the repo root."""
    return p if os.path.isabs(p) else os.path.join(ROOT, p)

# DJI thermal camera sensor specs (focal_mm, sensor_w_mm, sensor_h_mm)
SENSOR_SPECS = {
    "ZENMUSE XT2":  {"focal_mm": 13.0, "sensor_w_mm": 10.88, "sensor_h_mm": 8.71},
    "ZENMUSE H20T": {"focal_mm": 13.5, "sensor_w_mm":  8.64, "sensor_h_mm": 6.93},
    "ZENMUSE XT":   {"focal_mm": 9.0,  "sensor_w_mm": 10.88, "sensor_h_mm": 8.71},
    "DEFAULT":      {"focal_mm": 13.0, "sensor_w_mm": 10.88, "sensor_h_mm": 8.71},
}

CLASS_NAMES = {
    0: "hotspot",
    1: "bypass_diode",
    2: "hot_region",
    3: "cold_region",
}

WEIGHTS_DIR = os.path.join(os.path.dirname(__file__), "..", "weights")
os.makedirs(WEIGHTS_DIR, exist_ok=True)
_custom_weights = os.path.join(WEIGHTS_DIR, "yolov8m.pt")
# Fall back to ultralytics auto-download if no custom weights are present
MODEL_WEIGHTS = _custom_weights if os.path.exists(_custom_weights) else "yolov8m.pt"

CONF_THRESHOLD = 0.25
IOU_THRESHOLD  = 0.45
MIN_FRAMES_TRACKED = 2  # min frames a track must appear to be logged as a defect

OUTPUTS_DIR = os.path.join(os.path.dirname(__file__), "..", "outputs")
