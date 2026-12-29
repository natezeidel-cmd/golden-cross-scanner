"""Claude's $100k paper account. Claude decides the trades; this tool keeps the books honest.

Prices come only from the latest scan (docs/data.json: the flagged rows plus "quotes", which the
scanner fills in for every held ticker and the index ETFs), so trades fill at the scan's price.
Rules: long only, no leverage, no position over 20% of the account at the time of buying.

    python -m scanner.claude_trader status
    python -m scanner.claude_trader buy TICKER DOLLARS "reason"
    python -m scanner.claude_trader sell TICKER [SHARES|all] "reason"
    python -m scanner.claude_trader note "today's commentary"
    python -m scanner.claude_trader mark            # record today's value (run once per session)
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOK = ROOT / "docs" / "claude_portfolio.json"
DATA = ROOT / "docs" / "data.json"
START_CASH = 100_000.0
MAX_POSITION_PCT = 20.0


def load_book() -> dict:
    if BOOK.exists():
        return json.loads(BOOK.read_text())
    return {"start_cash": START_CASH, "started": None, "spy_start": None, "cash": START_CASH,
            "positions": {}, "trades": [], "history": [], "notes": []}


def save_book(b: dict) -> None:
    BOOK.write_text(json.dumps(b, indent=1))


def load_prices() -> tuple[dict[str, float], str]:
    d = json.loads(DATA.read_text())
    px = {t: q["price"] for t, q in (d.get("quotes") or {}).items() if q.get("price")}
    px.update({r["ticker"]: r["price"] for r in d.get("rows", []) if r.get("price")})
    return px, d.get("data_date") or date.today().isoformat()


def valuation(b: dict, px: dict[str, float]) -> dict:
    pos, total, missing = [], b["cash"], []
    for t, p in sorted(b["positions"].items()):
        price = px.get(t)
        if price is None:
            missing.append(t)
            price = p.get("last_price") or p["cost"] / p["shares"]
        value = p["shares"] * price
        total += value
        pos.append({"ticker": t, "shares": round(p["shares"], 4), "avg_cost": round(p["cost"] / p["shares"], 2),
                    "price": price, "value": round(value, 2), "pnl": round(value - p["cost"], 2),
                    "ret_pct": round((value / p["cost"] - 1) * 100, 2), "opened": p["opened"], "thesis": p.get("thesis")})
    spy = px.get("SPY")
    out = {"cash": round(b["cash"], 2), "total": round(total, 2),
           "return_pct": round((total / b["start_cash"] - 1) * 100, 2), "positions": pos, "missing_prices": missing}
    if spy and b.get("spy_start"):
        out["spy_return_pct"] = round((spy / b["spy_start"] - 1) * 100, 2)
    for p in pos:
        p["weight_pct"] = round(p["value"] / total * 100, 1)
    return out


def _start(b: dict, px: dict, day: str) -> None:
    if not b.get("started"):
        b["started"] = day
        b["spy_start"] = px.get("SPY")


def buy(b: dict, px: dict, day: str, t: str, dollars: float, reason: str) -> str:
    t = t.upper()
    if t not in px:
        raise SystemExit(f"No price for {t} in the latest scan; you can only trade tickers in docs/data.json.")
    if dollars <= 0 or dollars > b["cash"] + 1e-6:
        raise SystemExit(f"Can't spend ${dollars:,.2f}: cash is ${b['cash']:,.2f}.")
    total = valuation(b, px)["total"]
    held = b["positions"].get(t)
    after = (held["shares"] * px[t] if held else 0) + dollars
    if after > total * MAX_POSITION_PCT / 100 + 1e-6:
        raise SystemExit(f"{t} would be {after / total * 100:.1f}% of the account; the limit is {MAX_POSITION_PCT:.0f}%.")
    _start(b, px, day)
    shares = dollars / px[t]
    p = b["positions"].setdefault(t, {"shares": 0.0, "cost": 0.0, "opened": day, "thesis": reason})
    p["shares"] += shares
    p["cost"] += dollars
    p["last_price"] = px[t]
    b["cash"] -= dollars
    b["trades"].append({"date": day, "ticker": t, "side": "BUY", "shares": round(shares, 4), "price": px[t],
                        "value": round(dollars, 2), "reason": reason})
    return f"BUY {shares:.4f} {t} @ {px[t]:.2f} = ${dollars:,.2f}"


def sell(b: dict, px: dict, day: str, t: str, qty: str, reason: str) -> str:
    t = t.upper()
    p = b["positions"].get(t)
    if not p:
        raise SystemExit(f"Not holding {t}.")
    if t not in px:
        raise SystemExit(f"No price for {t} in the latest scan.")
    shares = p["shares"] if qty == "all" else min(float(qty), p["shares"])
    value = shares * px[t]
    cost = p["cost"] * shares / p["shares"]
    p["shares"] -= shares
    p["cost"] -= cost
    b["cash"] += value
    if p["shares"] < 1e-6:
        del b["positions"][t]
    b["trades"].append({"date": day, "ticker": t, "side": "SELL", "shares": round(shares, 4), "price": px[t],
                        "value": round(value, 2), "pnl": round(value - cost, 2), "reason": reason})
    return f"SELL {shares:.4f} {t} @ {px[t]:.2f} = ${value:,.2f} (profit {value - cost:+,.2f})"


def mark(b: dict, px: dict, day: str) -> dict:
    v = valuation(b, px)
    for t, p in b["positions"].items():
        if t in px:
            p["last_price"] = px[t]
    entry = {"date": day, "value": v["total"], "spy": px.get("SPY")}
    b["history"] = [h for h in b["history"] if h["date"] != day] + [entry]
    return v


def main(argv: list[str]) -> None:
    if not argv:
        raise SystemExit(__doc__)
    cmd, args = argv[0], argv[1:]
    b, (px, day) = load_book(), load_prices()
    if cmd == "status":
        print(json.dumps({"prices_as_of": day, **valuation(b, px), "started": b.get("started"),
                          "trades_so_far": len(b["trades"])}, indent=1))
        return
    if cmd == "buy":
        print(buy(b, px, day, args[0], float(args[1]), " ".join(args[2:]) or "no reason given"))
    elif cmd == "sell":
        print(sell(b, px, day, args[0], args[1] if len(args) > 1 else "all", " ".join(args[2:]) or "no reason given"))
    elif cmd == "note":
        b["notes"] = [n for n in b["notes"] if n["date"] != day] + [{"date": day, "text": " ".join(args)}]
    elif cmd == "mark":
        _start(b, px, day)
        print(json.dumps(mark(b, px, day), indent=1))
    else:
        raise SystemExit(__doc__)
    save_book(b)


if __name__ == "__main__":
    main(sys.argv[1:])
