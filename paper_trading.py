#!/usr/bin/env python3
"""Paper trading for QuantMuse: virtual money, real Binance prices, no orders.

Strategy (momentum with a market filter, diversified):
- Virtual balance $50, split into 5 slots of $10, spot only.
- Every run (hourly via cron) scans the top coins.
- Fills empty slots with the strongest coins only when BTC 24h change is
  better than -2% and the coin has positive 24h and 1h momentum with
  > $10M volume. One position per coin.
- Sells each position at +5% take-profit, -3% stop-loss, or after 48 hours.
- 0.1% fee is charged on both buy and sell, like Binance spot.

State lives in paper_state.json next to this file (git-ignored).
Run:  ./venv/bin/python paper_trading.py               # one hourly check
      ./venv/bin/python paper_trading.py --report      # print status only
      ./venv/bin/python paper_trading.py --seed BTC,ETH # manual paper buys
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE_PATH = ROOT / "paper_state.json"

SLOT_SIZE = 10.0
MAX_POSITIONS = 5
START_BALANCE = SLOT_SIZE * MAX_POSITIONS
FEE = 0.001
TAKE_PROFIT = 0.05
STOP_LOSS = -0.03
MAX_HOLD_HOURS = 48
BTC_FILTER_24H = -2.0
MIN_QUOTE_VOLUME = 10_000_000

SYMBOLS = [
    "BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "AVAX", "LINK",
    "DOT", "LTC", "NEAR", "UNI", "ATOM", "FIL", "INJ", "SUI", "PEPE",
    "WIF", "ARB", "OP", "TRX", "ETC", "XLM", "HBAR",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_state() -> dict:
    if STATE_PATH.is_file():
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if "positions" not in state:  # migrate single-position state
            old = state.pop("position", None)
            state["positions"] = [old] if old else []
            held = sum(p["cost"] for p in state["positions"])
            state["balance"] = START_BALANCE - held
        return state
    return {
        "balance": START_BALANCE,
        "positions": [],
        "trades": [],
        "started_at": now_iso(),
        "last_check": None,
    }


def save_state(state: dict) -> None:
    tmp = STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(STATE_PATH)


def fetch_market(client) -> dict:
    market = {}
    for base in SYMBOLS:
        sym = base + "USDT"
        try:
            t = client.get_ticker(symbol=sym)
            kl = client.get_klines(symbol=sym, interval="1h", limit=7)
            closes = [float(k[4]) for k in kl]
            market[base] = {
                "price": float(t["lastPrice"]),
                "change_24h": float(t["priceChangePercent"]),
                "change_1h": (closes[-1] / closes[-2] - 1) * 100,
                "change_5h": (closes[-1] / closes[-6] - 1) * 100,
                "quote_volume": float(t["quoteVolume"]),
            }
        except Exception:
            continue
    return market


def buy(state: dict, base: str, data: dict, reason: str) -> bool:
    cost = min(SLOT_SIZE, state["balance"])
    if cost < 5 or len(state["positions"]) >= MAX_POSITIONS:
        return False
    if any(p["symbol"] == base for p in state["positions"]):
        return False
    qty = cost * (1 - FEE) / data["price"]
    state["balance"] -= cost
    state["positions"].append({
        "symbol": base, "entry_price": data["price"], "qty": qty,
        "cost": cost, "entry_time": now_iso(),
    })
    state["trades"].append({
        "time": now_iso(), "side": "BUY", "symbol": base,
        "price": data["price"], "cost": round(cost, 4), "reason": reason,
    })
    print(f"BUY {base} @ ${data['price']:.6g} for ${cost:.2f} (paper)")
    return True


def report(state: dict, market: dict | None = None) -> str:
    total_value = state["balance"]
    lines = [f"Paper cash: ${state['balance']:.2f} "
             f"(started ${START_BALANCE:.2f}, {MAX_POSITIONS} slots of ${SLOT_SIZE:.0f})"]
    if state["positions"]:
        for pos in state["positions"]:
            line = (f"Holding {pos['symbol']} bought at ${pos['entry_price']:.6g} "
                    f"for ${pos['cost']:.2f} since {pos['entry_time']}")
            if market and pos["symbol"] in market:
                price = market[pos["symbol"]]["price"]
                value = pos["qty"] * price * (1 - FEE)
                total_value += value
                line += f" | now ${price:.6g}, value ${value:.2f} ({value - pos['cost']:+.2f})"
            lines.append(line)
    else:
        lines.append("No open positions (cash).")
    if market:
        lines.append(f"Total paper value: ${total_value:.2f} "
                     f"({total_value - START_BALANCE:+.2f})")
    closed = [t for t in state["trades"] if t["side"] == "SELL"]
    if closed:
        wins = sum(1 for t in closed if t["pnl"] > 0)
        lines.append(f"Closed trades: {len(closed)}, wins: {wins}, "
                     f"realized PnL: ${sum(t['pnl'] for t in closed):+.2f}")
        for t in closed[-5:]:
            lines.append(f"  {t['time']} SELL {t['symbol']} @ ${t['price']:.6g} "
                         f"PnL ${t['pnl']:+.2f} ({t['reason']})")
    else:
        lines.append("No closed trades yet.")
    lines.append(f"Last check: {state.get('last_check')}")
    return "\n".join(lines)


def main() -> int:
    from data_service.fetchers.binance_fetcher import BinanceFetcher

    state = load_state()
    client = BinanceFetcher().client
    market = fetch_market(client)
    state["last_check"] = now_iso()
    args = sys.argv[1:]

    if "--report" in args:
        save_state(state)
        print(report(state, market))
        return 0

    if "--seed" in args:
        seed = args[args.index("--seed") + 1].split(",")
        for base in seed:
            base = base.strip().upper()
            if base in market:
                d = market[base]
                buy(state, base, d,
                    f"manual seed by Alex, 24h {d['change_24h']:+.2f}%")
        save_state(state)
        print(report(state, market))
        return 0

    # Sell checks
    still_open = []
    for pos in state["positions"]:
        if pos["symbol"] not in market:
            still_open.append(pos)
            continue
        price = market[pos["symbol"]]["price"]
        change = price / pos["entry_price"] - 1
        held_hours = (
            datetime.now(timezone.utc)
            - datetime.fromisoformat(pos["entry_time"])
        ).total_seconds() / 3600
        reason = None
        if change >= TAKE_PROFIT:
            reason = "take-profit"
        elif change <= STOP_LOSS:
            reason = "stop-loss"
        elif held_hours >= MAX_HOLD_HOURS:
            reason = "max-hold"
        if reason:
            proceeds = pos["qty"] * price * (1 - FEE)
            pnl = proceeds - pos["cost"]
            state["balance"] += proceeds
            state["trades"].append({
                "time": now_iso(), "side": "SELL", "symbol": pos["symbol"],
                "price": price, "pnl": round(pnl, 4), "reason": reason,
            })
            print(f"SELL {pos['symbol']} @ ${price:.6g} ({reason}) PnL ${pnl:+.2f}")
        else:
            print(f"HOLD {pos['symbol']} @ ${price:.6g} ({change * 100:+.2f}%)")
            still_open.append(pos)
    state["positions"] = still_open

    # Fill empty slots
    btc_ok = market.get("BTC", {}).get("change_24h", -100) > BTC_FILTER_24H
    held = {p["symbol"] for p in state["positions"]}
    candidates = [
        (base, d) for base, d in market.items()
        if base not in held
        and d["change_24h"] > 0
        and d["change_1h"] > 0
        and d["quote_volume"] > MIN_QUOTE_VOLUME
    ]
    candidates.sort(key=lambda x: x[1]["change_24h"], reverse=True)
    bought = False
    if btc_ok:
        for base, d in candidates:
            if len(state["positions"]) >= MAX_POSITIONS:
                break
            if buy(state, base, d,
                   f"24h {d['change_24h']:+.2f}% 1h {d['change_1h']:+.2f}%"):
                bought = True
    if not bought and len(state["positions"]) < MAX_POSITIONS:
        why = "BTC filter" if not btc_ok else "no candidate"
        print(f"No buy ({why}). BTC 24h "
              f"{market.get('BTC', {}).get('change_24h', 0):+.2f}%")

    save_state(state)
    print(report(state, market))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
