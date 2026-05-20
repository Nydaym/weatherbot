import json
from datetime import datetime, timezone

from .config import BALANCE, MARKET_INDEX_FILE, MARKETS_DIR, STATE_FILE
from .locations import LOCATIONS


def market_path(city_slug, date_str):
    return MARKETS_DIR / f"{city_slug}_{date_str}.json"


def load_market(city_slug, date_str):
    p = market_path(city_slug, date_str)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return None


def write_market_index():
    markets = []
    for f in sorted(MARKETS_DIR.glob("*.json")):
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        markets.append({
            "path": f"data/markets/{f.name}",
            "city": m.get("city"),
            "city_name": m.get("city_name"),
            "date": m.get("date"),
            "status": m.get("status"),
            "has_position": bool(m.get("position")),
            "pnl": m.get("pnl"),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
    MARKET_INDEX_FILE.write_text(json.dumps({"markets": markets}, indent=2, ensure_ascii=False), encoding="utf-8")


def save_market(market):
    p = market_path(market["city"], market["date"])
    p.write_text(json.dumps(market, indent=2, ensure_ascii=False), encoding="utf-8")
    write_market_index()


def load_all_markets():
    markets = []
    for f in MARKETS_DIR.glob("*.json"):
        try:
            markets.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            pass
    return markets


def new_market(city_slug, date_str, event, hours):
    loc = LOCATIONS[city_slug]
    return {
        "city": city_slug,
        "city_name": loc["name"],
        "date": date_str,
        "unit": loc["unit"],
        "station": loc["station"],
        "event_end_date": event.get("endDate", ""),
        "hours_at_discovery": round(hours, 1),
        "status": "open",
        "position": None,
        "actual_temp": None,
        "resolved_outcome": None,
        "pnl": None,
        "forecast_snapshots": [],
        "market_snapshots": [],
        "all_outcomes": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {
        "balance": BALANCE,
        "starting_balance": BALANCE,
        "total_trades": 0,
        "wins": 0,
        "losses": 0,
        "peak_balance": BALANCE,
    }


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")

