import json
import re
from datetime import datetime, timezone

import requests


def get_polymarket_event(city_slug, month, day, year):
    slug = f"highest-temperature-in-{city_slug}-on-{month}-{day}-{year}"
    try:
        r = requests.get(f"https://gamma-api.polymarket.com/events?slug={slug}", timeout=(5, 8))
        data = r.json()
        if data and isinstance(data, list) and len(data) > 0:
            return data[0]
    except Exception:
        pass
    return None


def get_market(market_id, timeout=(3, 5)):
    r = requests.get(f"https://gamma-api.polymarket.com/markets/{market_id}", timeout=timeout)
    return r.json()


def get_market_price(market_id):
    try:
        prices = json.loads(get_market(market_id).get("outcomePrices", "[0.5,0.5]"))
        return float(prices[0])
    except Exception:
        return None


def check_market_resolved(market_id):
    try:
        data = get_market(market_id, timeout=(5, 8))
        if not data.get("closed", False):
            return None
        prices = json.loads(data.get("outcomePrices", "[0.5,0.5]"))
        yes_price = float(prices[0])
        if yes_price >= 0.95:
            return True
        if yes_price <= 0.05:
            return False
        return None
    except Exception as e:
        print(f"  [RESOLVE] {market_id}: {e}")
    return None


def parse_temp_range(question):
    if not question:
        return None
    num = r"(-?\d+(?:\.\d+)?)"
    unit = r"(?:[^0-9A-Za-z-]+)?[FC]"
    if re.search(r"or below", question, re.IGNORECASE):
        m = re.search(num + unit + r" or below", question, re.IGNORECASE)
        if m:
            return (-999.0, float(m.group(1)))
    if re.search(r"or higher", question, re.IGNORECASE):
        m = re.search(num + unit + r" or higher", question, re.IGNORECASE)
        if m:
            return (float(m.group(1)), 999.0)
    m = re.search(r"between " + num + r"-" + num + unit, question, re.IGNORECASE)
    if m:
        return (float(m.group(1)), float(m.group(2)))
    m = re.search(r"be " + num + unit + r" on", question, re.IGNORECASE)
    if m:
        v = float(m.group(1))
        return (v, v)
    return None


def hours_to_resolution(end_date_str):
    try:
        end = datetime.fromisoformat(end_date_str.replace("Z", "+00:00"))
        return max(0.0, (end - datetime.now(timezone.utc)).total_seconds() / 3600)
    except Exception:
        return 999.0
