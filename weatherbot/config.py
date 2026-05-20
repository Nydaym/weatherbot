import json
from pathlib import Path


CONFIG_FILE = Path("config.json")


def load_config(path=CONFIG_FILE):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


CFG = load_config()

BALANCE = CFG.get("balance", 10000.0)
MAX_BET = CFG.get("max_bet", 20.0)
MIN_EV = CFG.get("min_ev", 0.10)
MAX_PRICE = CFG.get("max_price", 0.45)
MIN_VOLUME = CFG.get("min_volume", 500)
MIN_HOURS = CFG.get("min_hours", 2.0)
MAX_HOURS = CFG.get("max_hours", 72.0)
KELLY_FRACTION = CFG.get("kelly_fraction", 0.25)
MAX_SLIPPAGE = CFG.get("max_slippage", 0.03)
SCAN_INTERVAL = CFG.get("scan_interval", 3600)
CALIBRATION_MIN = CFG.get("calibration_min", 30)
VC_KEY = CFG.get("vc_key", "")

SIGMA_F = 2.0
SIGMA_C = 1.2
MONITOR_INTERVAL = 600

DATA_DIR = Path("data")
MARKETS_DIR = DATA_DIR / "markets"
STATE_FILE = DATA_DIR / "state.json"
CALIBRATION_FILE = DATA_DIR / "calibration.json"
MARKET_INDEX_FILE = DATA_DIR / "market_index.json"


def ensure_data_dirs():
    DATA_DIR.mkdir(exist_ok=True)
    MARKETS_DIR.mkdir(exist_ok=True)


ensure_data_dirs()

