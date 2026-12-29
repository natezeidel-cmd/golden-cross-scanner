"""Claude's paper accounts. Claude decides the trades; this tool keeps the books honest.

Two separate $100k books:
  long  (docs/claude_portfolio.json)        buys stocks; long only, no leverage.
  short (docs/claude_short_portfolio.json)  sells short stocks on the scan's death-cross list.

Prices come only from the latest scan (docs/data.json: the flagged rows, the death-cross list and
"quotes", which the scanner fills in for every held ticker and the index ETFs), so trades fill at
the scan's price. No position may be over 20% of its account when opened or added to; the short
book's total shorts may not exceed the account's value (no leverage).

    python -m scanner.claude_trader [--book short] status
    python -m scanner.claude_trader buy TICKER DOLLARS "reason"              (long book)
    python -m scanner.claude_trader sell TICKER [SHARES|all] "reason"        (long book)
    python -m scanner.claude_trader --book short short TICKER DOLLARS "reason"
    python -m scanner.claude_trader --book short cover TICKER [SHARES|all] "reason"
    python -m scanner.claude_trader [--book short] note "today's commentary"
    python -m scanner.claude_trader [--book short] mark   # record today's value (once per session)
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOK = ROOT / "docs" / "claude_portfolio.json"
SHORT_BOOK = ROOT / "docs" / "claude_short_portfolio.json"
DATA = ROOT / "docs" / "data.json"
START_CASH = 100_000.0
MAX_POSITION_PCT = 20.0


def book_path(kind: str) -> Path:
    return SHORT_BOOK if kind == "short" else BOOK


def load_book(kind: str = "long") -> dict:
    path = book_path(kind)
    if path.exists():
        return json.loads(path.read_text())
    return {"kind": kind, "start_cash": START_CASH, "started": None, "spy_start": None, "cash": START_CASH,
            "positions": {}, "trades": [], "history": [], "notes": []}


def save_book(b: dict, kind: str = "long") -> None:
    book_path(kind).write_text(json.dumps(b, indent=1))


def load_data() -> dict:
    return json.loads(DATA.read_text())


def load_prices() -> tuple[dict[str, float], str]:
    d = load_data()
    px = {t: q["price"] for t, q in (d.get("quotes") or {}).items() if q.get("price")}
    px.update({r["ticker"]: r["price"] for r in d.get("death_rows", []) if r.get("price")})
    px.update({r["ticker"]: r["price"] for r in d.get("rows", []) if r.get("price")})
    return px, d.get("data_date") or date.today().isoformat()


def death_list() -> set[str]:
    return {r["ticker"] for r in load_data().get("death_rows", [])}


def valuation(b: dict, px: dict[str, float]) -> dict:
    short = b.get("kind") == "short"
    pos, total, exposure, missing = [], b["cash"], 0.0, []
    for t, p in sorted(b["positions"].items()):
        price = px.get(t)
        if price is None:
            missing.append(t)
            price = p.get("last_price") or p["cost"] / p["shares"]
        mv = p["shares"] * price
        exposure += mv
        total += -mv if short else mv
        pnl = p["cost"] - mv if short else mv - p["cost"]
        pos.append({"ticker": t, "shares": round(p["shares"], 4), "avg_price": round(p["cost"] / p["shares"], 2),
                    "price": price, "market_value": round(mv, 2), "pnl": round(pnl, 2),
                    "ret_pct": round(pnl / p["cost"] * 100, 2), "opened": p["opened"], "thesis": p.get("thesis")})
    spy = px.get("SPY")
    out = {"book": "short" if short else "long", "cash": round(b["cash"], 2), "total": round(total, 2),
           "return_pct": round((total / b["start_cash"] - 1) * 100, 2), "positions": pos, "missing_prices": missing}
    if short:
        out["short_exposure"] = round(exposure, 2)
        out["short_exposure_pct"] = round(exposure / total * 100, 1) if total > 0 else None
    if spy and b.get("spy_start"):
        out["spy_return_pct"] = round((spy / b["spy_start"] - 1) * 100, 2)
    for p in pos:
        p["weight_pct"] = round(p["market_value"] / total * 100, 1) if total > 0 else None
    return out


def _start(b: dict, px: dict, day: str) -> None:
    if not b.get("started"):
        b["started"] = day
        b["spy_start"] = px.get("SPY")


def _open(b: dict, px: dict, day: str, t: str, dollars: float, reason: str, side: str) -> str:
    """Buy (long book) or sell short (short book) `dollars` worth of t."""
    t = t.upper()
    if t not in px:
        raise SystemExit(f"No price for {t} in the latest scan; you can only trade tickers in docs/data.json.")
    v = valuation(b, px)
    total = v["total"]
    if dollars <= 0:
        raise SystemExit("The amount must be positive.")
    held = b["positions"].get(t)
    after = (held["shares"] * px[t] if held else 0) + dollars
    if after > total * MAX_POSITION_PCT / 100 + 1e-6:
        raise SystemExit(f"{t} would be {after / total * 100:.1f}% of the account; the limit is {MAX_POSITION_PCT:.0f}%.")
    if side == "BUY" and dollars > b["cash"] + 1e-6:
        raise SystemExit(f"Can't spend ${dollars:,.2f}: cash is ${b['cash']:,.2f}.")
    if side == "SHORT":
        if not held and t not in death_list():
            raise SystemExit(f"{t} isn't on today's death-cross list (data.json death_rows); the short book only opens shorts there.")
        if v["short_exposure"] + dollars > total + 1e-6:
            raise SystemExit(f"Total shorts would be ${v['short_exposure'] + dollars:,.0f}, more than the account's "
                             f"${total:,.0f}; no leverage.")
    _start(b, px, day)
    shares = dollars / px[t]
    p = b["positions"].setdefault(t, {"shares": 0.0, "cost": 0.0, "opened": day, "thesis": reason})
    p["shares"] += shares
    p["cost"] += dollars
    p["last_price"] = px[t]
    b["cash"] += dollars if side == "SHORT" else -dollars
    b["trades"].append({"date": day, "ticker": t, "side": side, "shares": round(shares, 4), "price": px[t],
                        "value": round(dollars, 2), "reason": reason})
    return f"{side} {shares:.4f} {t} @ {px[t]:.2f} = ${dollars:,.2f}"


def _close(b: dict, px: dict, day: str, t: str, qty: str, reason: str, side: str) -> str:
    """Sell (long book) or buy to cover (short book)."""
    t = t.upper()
    p = b["positions"].get(t)
    if not p:
        raise SystemExit(f"No position in {t}.")
    if t not in px:
        raise SystemExit(f"No price for {t} in the latest scan.")
    shares = p["shares"] if qty == "all" else min(float(qty), p["shares"])
    value = shares * px[t]
    cost = p["cost"] * shares / p["shares"]
    pnl = cost - value if side == "COVER" else value - cost
    p["shares"] -= shares
    p["cost"] -= cost
    b["cash"] += -value if side == "COVER" else value
    if p["shares"] < 1e-6:
        del b["positions"][t]
    b["trades"].append({"date": day, "ticker": t, "side": side, "shares": round(shares, 4), "price": px[t],
                        "value": round(value, 2), "pnl": round(pnl, 2), "reason": reason})
    return f"{side} {shares:.4f} {t} @ {px[t]:.2f} = ${value:,.2f} (profit {pnl:+,.2f})"


def buy(b, px, day, t, dollars, reason):
    return _open(b, px, day, t, dollars, reason, "BUY")


def sell(b, px, day, t, qty, reason):
    return _close(b, px, day, t, qty, reason, "SELL")


def short(b, px, day, t, dollars, reason):
    return _open(b, px, day, t, dollars, reason, "SHORT")


def cover(b, px, day, t, qty, reason):
    return _close(b, px, day, t, qty, reason, "COVER")


def mark(b: dict, px: dict, day: str) -> dict:
    v = valuation(b, px)
    for t, p in b["positions"].items():
        if t in px:
            p["last_price"] = px[t]
    entry = {"date": day, "value": v["total"], "spy": px.get("SPY")}
    b["history"] = [h for h in b["history"] if h["date"] != day] + [entry]
    return v


def main(argv: list[str]) -> None:
    kind = "long"
    if argv[:1] == ["--book"]:
        kind, argv = argv[1], argv[2:]
        if kind not in ("long", "short"):
            raise SystemExit("--book must be long or short")
    if not argv:
        raise SystemExit(__doc__)
    cmd, args = argv[0], argv[1:]
    b, (px, day) = load_book(kind), load_prices()
    b.setdefault("kind", kind)
    allowed = {"long": {"buy", "sell"}, "short": {"short", "cover"}}[kind] | {"status", "note", "mark"}
    if cmd not in allowed:
        raise SystemExit(f"'{cmd}' isn't available in the {kind} book.\n" + __doc__)
    reason = lambda k: " ".join(args[k:]) or "no reason given"
    if cmd == "status":
        print(json.dumps({"prices_as_of": day, **valuation(b, px), "started": b.get("started"),
                          "trades_so_far": len(b["trades"])}, indent=1))
        return
    if cmd == "buy":
        print(buy(b, px, day, args[0], float(args[1]), reason(2)))
    elif cmd == "short":
        print(short(b, px, day, args[0], float(args[1]), reason(2)))
    elif cmd in ("sell", "cover"):
        qty = args[1] if len(args) > 1 else "all"
        print((sell if cmd == "sell" else cover)(b, px, day, args[0], qty, reason(2)))
    elif cmd == "note":
        b["notes"] = [n for n in b["notes"] if n["date"] != day] + [{"date": day, "text": " ".join(args)}]
    elif cmd == "mark":
        _start(b, px, day)
        print(json.dumps(mark(b, px, day), indent=1))
    save_book(b, kind)


if __name__ == "__main__":
    main(sys.argv[1:])
