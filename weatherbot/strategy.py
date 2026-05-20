import json
import time
from datetime import datetime, timedelta, timezone

import requests

from .calibration import get_sigma, run_calibration, set_calibration
from .config import (
    BALANCE,
    CALIBRATION_MIN,
    DATA_DIR,
    MAX_HOURS,
    MAX_BET,
    MAX_PRICE,
    MAX_SLIPPAGE,
    MIN_EV,
    MIN_HOURS,
    MIN_VOLUME,
    MONITOR_INTERVAL,
    SCAN_INTERVAL,
)
from .locations import LOCATIONS, MONTHS
from .math_utils import bet_size, bucket_prob, calc_ev, calc_kelly, in_bucket
from .polymarket import check_market_resolved, get_market, get_polymarket_event, hours_to_resolution, parse_temp_range
from .storage import load_all_markets, load_market, load_state, new_market, save_market, save_state
from .weather import get_ecmwf, get_hrrr, get_metar


def take_forecast_snapshot(city_slug, dates):
    now_str = datetime.now(timezone.utc).isoformat()
    ecmwf = get_ecmwf(city_slug, dates)
    hrrr = get_hrrr(city_slug, dates)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    snapshots = {}
    for date in dates:
        snap = {
            "ts": now_str,
            "ecmwf": ecmwf.get(date),
            "hrrr": hrrr.get(date) if date <= (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%d") else None,
            "metar": get_metar(city_slug) if date == today else None,
        }
        loc = LOCATIONS[city_slug]
        if loc["region"] == "us" and snap["hrrr"] is not None:
            snap["best"] = snap["hrrr"]
            snap["best_source"] = "hrrr"
        elif snap["ecmwf"] is not None:
            snap["best"] = snap["ecmwf"]
            snap["best_source"] = "ecmwf"
        else:
            snap["best"] = None
            snap["best_source"] = None
        snapshots[date] = snap
    return snapshots


def _extract_outcomes(event):
    outcomes = []
    for market in event.get("markets", []):
        question = market.get("question", "")
        mid = str(market.get("id", ""))
        volume = float(market.get("volume", 0))
        rng = parse_temp_range(question)
        if not rng:
            continue
        try:
            prices = json.loads(market.get("outcomePrices", "[0.5,0.5]"))
            bid = float(prices[0])
            ask = float(prices[1]) if len(prices) > 1 else bid
        except Exception:
            continue
        outcomes.append({
            "question": question,
            "market_id": mid,
            "range": rng,
            "bid": round(bid, 4),
            "ask": round(ask, 4),
            "price": round(bid, 4),
            "spread": round(ask - bid, 4),
            "volume": round(volume, 0),
        })
    outcomes.sort(key=lambda x: x["range"][0])
    return outcomes


def _maybe_close_position(mkt, outcomes, forecast_temp, snap, loc):
    closed = 0
    balance_delta = 0.0
    pos = mkt.get("position")
    if not pos or pos.get("status") != "open":
        return balance_delta, closed

    current_price = None
    matched = None
    for outcome in outcomes:
        if outcome["market_id"] == pos["market_id"]:
            current_price = outcome["price"]
            matched = outcome
            break

    if current_price is not None and matched is not None:
        current_price = matched.get("bid", current_price)
        entry = pos["entry_price"]
        stop = pos.get("stop_price", entry * 0.80)
        if current_price >= entry * 1.20 and stop < entry:
            pos["stop_price"] = entry
            pos["trailing_activated"] = True
        if current_price <= stop:
            pnl = round((current_price - entry) * pos["shares"], 2)
            balance_delta += pos["cost"] + pnl
            pos["closed_at"] = snap.get("ts")
            pos["close_reason"] = "stop_loss" if current_price < entry else "trailing_stop"
            pos["exit_price"] = current_price
            pos["pnl"] = pnl
            pos["status"] = "closed"
            closed += 1
            reason = "STOP" if current_price < entry else "TRAILING BE"
            print(f"  [{reason}] {loc['name']} {mkt['date']} | entry ${entry:.3f} exit ${current_price:.3f} | PnL: {'+' if pnl >= 0 else ''}{pnl:.2f}")

    if forecast_temp is None or pos.get("status") != "open":
        return balance_delta, closed

    old_bucket_low = pos["bucket_low"]
    old_bucket_high = pos["bucket_high"]
    buffer = 2.0 if loc["unit"] == "F" else 1.0
    mid_bucket = (old_bucket_low + old_bucket_high) / 2 if old_bucket_low != -999 and old_bucket_high != 999 else forecast_temp
    forecast_far = abs(forecast_temp - mid_bucket) > (abs(mid_bucket - old_bucket_low) + buffer)
    if in_bucket(forecast_temp, old_bucket_low, old_bucket_high) or not forecast_far:
        return balance_delta, closed

    for outcome in outcomes:
        if outcome["market_id"] == pos["market_id"]:
            current_price = outcome["price"]
            break
    else:
        return balance_delta, closed

    pnl = round((current_price - pos["entry_price"]) * pos["shares"], 2)
    balance_delta += pos["cost"] + pnl
    pos["closed_at"] = snap.get("ts")
    pos["close_reason"] = "forecast_changed"
    pos["exit_price"] = current_price
    pos["pnl"] = pnl
    pos["status"] = "closed"
    closed += 1
    print(f"  [CLOSE] {loc['name']} {mkt['date']} - forecast changed | PnL: {'+' if pnl >= 0 else ''}{pnl:.2f}")
    return balance_delta, closed


def _build_signal(city_slug, outcomes, forecast_temp, best_source, balance):
    sigma = get_sigma(city_slug, best_source or "ecmwf")
    matched_bucket = None
    for outcome in outcomes:
        t_low, t_high = outcome["range"]
        if in_bucket(forecast_temp, t_low, t_high):
            matched_bucket = outcome
            break
    if not matched_bucket or matched_bucket["volume"] < MIN_VOLUME:
        return None

    t_low, t_high = matched_bucket["range"]
    bid = matched_bucket.get("bid", matched_bucket["price"])
    ask = matched_bucket.get("ask", matched_bucket["price"])
    p = bucket_prob(forecast_temp, t_low, t_high, sigma)
    ev = calc_ev(p, ask)
    if ev < MIN_EV:
        return None
    kelly = calc_kelly(p, ask)
    size = bet_size(kelly, balance)
    if size < 0.50:
        return None
    return {
        "market_id": matched_bucket["market_id"],
        "question": matched_bucket["question"],
        "bucket_low": t_low,
        "bucket_high": t_high,
        "entry_price": ask,
        "bid_at_entry": bid,
        "spread": matched_bucket.get("spread", 0),
        "shares": round(size / ask, 2),
        "cost": size,
        "p": round(p, 4),
        "ev": round(ev, 4),
        "kelly": round(kelly, 4),
        "forecast_temp": forecast_temp,
        "forecast_src": best_source,
        "sigma": sigma,
        "status": "open",
        "pnl": None,
        "exit_price": None,
        "close_reason": None,
        "closed_at": None,
    }


def _refresh_real_entry(signal, loc, date):
    try:
        mdata = get_market(signal["market_id"], timeout=(3, 5))
        real_ask = float(mdata.get("bestAsk", signal["entry_price"]))
        real_bid = float(mdata.get("bestBid", signal["bid_at_entry"]))
        real_spread = round(real_ask - real_bid, 4)
        if real_spread > MAX_SLIPPAGE or real_ask >= MAX_PRICE:
            print(f"  [SKIP] {loc['name']} {date} - real ask ${real_ask:.3f} spread ${real_spread:.3f}")
            return None
        signal["entry_price"] = real_ask
        signal["bid_at_entry"] = real_bid
        signal["spread"] = real_spread
        signal["shares"] = round(signal["cost"] / real_ask, 2)
        signal["ev"] = round(calc_ev(signal["p"], real_ask), 4)
    except Exception as e:
        print(f"  [WARN] Could not fetch real ask for {signal['market_id']}: {e}")
    return signal


def scan_and_update():
    now = datetime.now(timezone.utc)
    state = load_state()
    balance = state["balance"]
    new_pos = 0
    closed = 0
    resolved = 0

    for city_slug, loc in LOCATIONS.items():
        unit_sym = "F" if loc["unit"] == "F" else "C"
        print(f"  -> {loc['name']}...", end=" ", flush=True)

        try:
            dates = [(now + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(4)]
            snapshots = take_forecast_snapshot(city_slug, dates)
            time.sleep(0.3)
        except Exception as e:
            print(f"skipped ({e})")
            continue

        for i, date in enumerate(dates):
            dt = datetime.strptime(date, "%Y-%m-%d")
            event = get_polymarket_event(city_slug, MONTHS[dt.month - 1], dt.day, dt.year)
            if not event:
                continue

            end_date = event.get("endDate", "")
            hours = hours_to_resolution(end_date) if end_date else 0
            horizon = f"D+{i}"
            mkt = load_market(city_slug, date)
            if mkt is None:
                if hours < MIN_HOURS or hours > MAX_HOURS:
                    continue
                mkt = new_market(city_slug, date, event, hours)
            if mkt["status"] == "resolved":
                continue

            outcomes = _extract_outcomes(event)
            mkt["all_outcomes"] = outcomes
            snap = snapshots.get(date, {})
            forecast_snap = {
                "ts": snap.get("ts"),
                "horizon": horizon,
                "hours_left": round(hours, 1),
                "ecmwf": snap.get("ecmwf"),
                "hrrr": snap.get("hrrr"),
                "metar": snap.get("metar"),
                "best": snap.get("best"),
                "best_source": snap.get("best_source"),
            }
            mkt["forecast_snapshots"].append(forecast_snap)

            top = max(outcomes, key=lambda x: x["price"]) if outcomes else None
            mkt["market_snapshots"].append({
                "ts": snap.get("ts"),
                "top_bucket": f"{top['range'][0]}-{top['range'][1]}{unit_sym}" if top else None,
                "top_price": top["price"] if top else None,
            })

            forecast_temp = snap.get("best")
            best_source = snap.get("best_source")
            balance_delta, newly_closed = _maybe_close_position(mkt, outcomes, forecast_temp, snap, loc)
            balance += balance_delta
            closed += newly_closed

            if not mkt.get("position") and forecast_temp is not None and hours >= MIN_HOURS:
                signal = _build_signal(city_slug, outcomes, forecast_temp, best_source, balance)
                if signal:
                    signal["opened_at"] = snap.get("ts")
                    signal = _refresh_real_entry(signal, loc, date)
                if signal and signal["entry_price"] < MAX_PRICE:
                    balance -= signal["cost"]
                    mkt["position"] = signal
                    state["total_trades"] += 1
                    new_pos += 1
                    bucket_label = f"{signal['bucket_low']}-{signal['bucket_high']}{unit_sym}"
                    print(
                        f"  [BUY]  {loc['name']} {horizon} {date} | {bucket_label} | "
                        f"${signal['entry_price']:.3f} | EV {signal['ev']:+.2f} | "
                        f"${signal['cost']:.2f} ({signal['forecast_src'].upper()})"
                    )

            if hours < 0.5 and mkt["status"] == "open":
                mkt["status"] = "closed"

            save_market(mkt)
            time.sleep(0.1)

        print("ok")

    for mkt in load_all_markets():
        if mkt["status"] == "resolved":
            continue
        pos = mkt.get("position")
        if not pos or pos.get("status") != "open":
            continue
        market_id = pos.get("market_id")
        if not market_id:
            continue
        won = check_market_resolved(market_id)
        if won is None:
            continue

        price = pos["entry_price"]
        size = pos["cost"]
        shares = pos["shares"]
        pnl = round(shares * (1 - price), 2) if won else round(-size, 2)
        balance += size + pnl
        pos["exit_price"] = 1.0 if won else 0.0
        pos["pnl"] = pnl
        pos["close_reason"] = "resolved"
        pos["closed_at"] = now.isoformat()
        pos["status"] = "closed"
        mkt["pnl"] = pnl
        mkt["status"] = "resolved"
        mkt["resolved_outcome"] = "win" if won else "loss"

        if won:
            state["wins"] += 1
        else:
            state["losses"] += 1

        result = "WIN" if won else "LOSS"
        print(f"  [{result}] {mkt['city_name']} {mkt['date']} | PnL: {'+' if pnl >= 0 else ''}{pnl:.2f}")
        resolved += 1
        save_market(mkt)
        time.sleep(0.3)

    state["balance"] = round(balance, 2)
    state["peak_balance"] = max(state.get("peak_balance", balance), balance)
    save_state(state)

    all_mkts = load_all_markets()
    resolved_count = len([m for m in all_mkts if m["status"] == "resolved"])
    if resolved_count >= CALIBRATION_MIN:
        set_calibration(run_calibration(all_mkts))

    return new_pos, closed, resolved


def monitor_positions():
    markets = load_all_markets()
    open_pos = [m for m in markets if m.get("position") and m["position"].get("status") == "open"]
    if not open_pos:
        return 0

    state = load_state()
    balance = state["balance"]
    closed = 0

    for mkt in open_pos:
        pos = mkt["position"]
        mid = pos["market_id"]
        current_price = None
        try:
            best_bid = get_market(mid, timeout=(3, 5)).get("bestBid")
            if best_bid is not None:
                current_price = float(best_bid)
        except Exception:
            pass

        if current_price is None:
            for outcome in mkt.get("all_outcomes", []):
                if outcome["market_id"] == mid:
                    current_price = outcome.get("bid", outcome["price"])
                    break
        if current_price is None:
            continue

        entry = pos["entry_price"]
        stop = pos.get("stop_price", entry * 0.80)
        city_name = LOCATIONS.get(mkt["city"], {}).get("name", mkt["city"])
        end_date = mkt.get("event_end_date", "")
        hours_left = hours_to_resolution(end_date) if end_date else 999.0

        if hours_left < 24:
            take_profit = None
        elif hours_left < 48:
            take_profit = 0.85
        else:
            take_profit = 0.75

        if current_price >= entry * 1.20 and stop < entry:
            pos["stop_price"] = entry
            pos["trailing_activated"] = True
            print(f"  [TRAILING] {city_name} {mkt['date']} - stop moved to breakeven ${entry:.3f}")

        take_triggered = take_profit is not None and current_price >= take_profit
        stop_triggered = current_price <= stop

        if take_triggered or stop_triggered:
            pnl = round((current_price - entry) * pos["shares"], 2)
            balance += pos["cost"] + pnl
            pos["closed_at"] = datetime.now(timezone.utc).isoformat()
            if take_triggered:
                pos["close_reason"] = "take_profit"
                reason = "TAKE"
            elif current_price < entry:
                pos["close_reason"] = "stop_loss"
                reason = "STOP"
            else:
                pos["close_reason"] = "trailing_stop"
                reason = "TRAILING BE"
            pos["exit_price"] = current_price
            pos["pnl"] = pnl
            pos["status"] = "closed"
            closed += 1
            print(f"  [{reason}] {city_name} {mkt['date']} | entry ${entry:.3f} exit ${current_price:.3f} | {hours_left:.0f}h left | PnL: {'+' if pnl >= 0 else ''}{pnl:.2f}")
            save_market(mkt)

    if closed:
        state["balance"] = round(balance, 2)
        save_state(state)
    return closed


def run_loop():
    print(f"\n{'=' * 55}")
    print("  WEATHERBET - STARTING")
    print(f"{'=' * 55}")
    print(f"  Cities:     {len(LOCATIONS)}")
    print(f"  Balance:    ${BALANCE:,.0f} | Max bet: ${MAX_BET}")
    print(f"  Scan:       {SCAN_INTERVAL // 60} min | Monitor: {MONITOR_INTERVAL // 60} min")
    print("  Sources:    ECMWF + HRRR(US) + METAR(D+0)")
    print(f"  Data:       {DATA_DIR.resolve()}")
    print("  Ctrl+C to stop\n")

    last_full_scan = 0
    while True:
        now_ts = time.time()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if now_ts - last_full_scan >= SCAN_INTERVAL:
            print(f"[{now_str}] full scan...")
            try:
                new_pos, closed, resolved = scan_and_update()
                state = load_state()
                print(f"  balance: ${state['balance']:,.2f} | new: {new_pos} | closed: {closed} | resolved: {resolved}")
                last_full_scan = time.time()
            except KeyboardInterrupt:
                print("\n  Stopping - saving state...")
                save_state(load_state())
                print("  Done. Bye!")
                break
            except requests.exceptions.ConnectionError:
                print("  Connection lost - waiting 60 sec")
                time.sleep(60)
                continue
            except Exception as e:
                print(f"  Error: {e} - waiting 60 sec")
                time.sleep(60)
                continue
        else:
            print(f"[{now_str}] monitoring positions...")
            try:
                stopped = monitor_positions()
                if stopped:
                    state = load_state()
                    print(f"  balance: ${state['balance']:,.2f}")
            except Exception as e:
                print(f"  Monitor error: {e}")

        try:
            time.sleep(MONITOR_INTERVAL)
        except KeyboardInterrupt:
            print("\n  Stopping - saving state...")
            save_state(load_state())
            print("  Done. Bye!")
            break
