import sys

from .calibration import load_cal, set_calibration
from .locations import LOCATIONS
from .storage import load_all_markets, load_state
from .strategy import run_loop


def print_status():
    state = load_state()
    markets = load_all_markets()
    open_pos = [m for m in markets if m.get("position") and m["position"].get("status") == "open"]
    resolved = [m for m in markets if m["status"] == "resolved" and m.get("pnl") is not None]

    bal = state["balance"]
    start = state["starting_balance"]
    ret_pct = (bal - start) / start * 100
    wins = state["wins"]
    losses = state["losses"]
    total = wins + losses

    print(f"\n{'=' * 55}")
    print("  WEATHERBET - STATUS")
    print(f"{'=' * 55}")
    print(f"  Balance:     ${bal:,.2f}  (start ${start:,.2f}, {'+' if ret_pct >= 0 else ''}{ret_pct:.1f}%)")
    print(f"  Trades:      {total} | W: {wins} | L: {losses} | WR: {wins / total:.0%}" if total else "  No trades yet")
    print(f"  Open:        {len(open_pos)}")
    print(f"  Resolved:    {len(resolved)}")

    if open_pos:
        print("\n  Open positions:")
        total_unrealized = 0.0
        for market in open_pos:
            pos = market["position"]
            unit_sym = "F" if market["unit"] == "F" else "C"
            label = f"{pos['bucket_low']}-{pos['bucket_high']}{unit_sym}"
            current_price = pos["entry_price"]
            if market.get("market_snapshots"):
                for outcome in market.get("all_outcomes", []):
                    if outcome["market_id"] == pos["market_id"]:
                        current_price = outcome["price"]
                        break

            unrealized = round((current_price - pos["entry_price"]) * pos["shares"], 2)
            total_unrealized += unrealized
            pnl_str = f"{'+' if unrealized >= 0 else ''}{unrealized:.2f}"
            print(
                f"    {market['city_name']:<16} {market['date']} | {label:<14} | "
                f"entry ${pos['entry_price']:.3f} -> ${current_price:.3f} | "
                f"PnL: {pnl_str} | {pos['forecast_src'].upper()}"
            )

        sign = "+" if total_unrealized >= 0 else ""
        print(f"\n  Unrealized PnL: {sign}{total_unrealized:.2f}")

    print(f"{'=' * 55}\n")


def print_report():
    markets = load_all_markets()
    resolved = [m for m in markets if m["status"] == "resolved" and m.get("pnl") is not None]

    print(f"\n{'=' * 55}")
    print("  WEATHERBET - FULL REPORT")
    print(f"{'=' * 55}")
    if not resolved:
        print("  No resolved markets yet.")
        return

    total_pnl = sum(m["pnl"] for m in resolved)
    wins = [m for m in resolved if m["resolved_outcome"] == "win"]
    losses = [m for m in resolved if m["resolved_outcome"] == "loss"]

    print(f"\n  Total resolved: {len(resolved)}")
    print(f"  Wins:           {len(wins)} | Losses: {len(losses)}")
    print(f"  Win rate:       {len(wins) / len(resolved):.0%}")
    print(f"  Total PnL:      {'+' if total_pnl >= 0 else ''}{total_pnl:.2f}")

    print("\n  By city:")
    for city in sorted(set(m["city"] for m in resolved)):
        group = [m for m in resolved if m["city"] == city]
        won = len([m for m in group if m["resolved_outcome"] == "win"])
        pnl = sum(m["pnl"] for m in group)
        name = LOCATIONS[city]["name"]
        print(f"    {name:<16} {won}/{len(group)} ({won / len(group):.0%})  PnL: {'+' if pnl >= 0 else ''}{pnl:.2f}")

    print("\n  Market details:")
    for market in sorted(resolved, key=lambda x: x["date"]):
        pos = market.get("position", {})
        unit_sym = "F" if market["unit"] == "F" else "C"
        snaps = market.get("forecast_snapshots", [])
        first_fc = snaps[0]["best"] if snaps else None
        last_fc = snaps[-1]["best"] if snaps else None
        label = f"{pos.get('bucket_low')}-{pos.get('bucket_high')}{unit_sym}" if pos else "no position"
        result = market["resolved_outcome"].upper()
        pnl_str = f"{'+' if market['pnl'] >= 0 else ''}{market['pnl']:.2f}" if market["pnl"] is not None else "-"
        fc_str = f"forecast {first_fc}->{last_fc}{unit_sym}" if first_fc else "no forecast"
        actual = f"actual {market['actual_temp']}{unit_sym}" if market["actual_temp"] else ""
        print(f"    {market['city_name']:<16} {market['date']} | {label:<14} | {fc_str} | {actual} | {result} {pnl_str}")

    print(f"{'=' * 55}\n")


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    cmd = argv[0] if argv else "run"
    if cmd == "run":
        set_calibration(load_cal())
        run_loop()
    elif cmd == "status":
        set_calibration(load_cal())
        print_status()
    elif cmd == "report":
        set_calibration(load_cal())
        print_report()
    else:
        print("Usage: python weatherbet.py [run|status|report]")


if __name__ == "__main__":
    main()
