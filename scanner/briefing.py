"""The morning briefing (top of the pre-open email) and watchlist alerts (top of every scan email).

Built from the dashboard data the scan just wrote (docs/data.json) and the two NZ paper accounts,
so it adds no requests to Yahoo.
"""
from __future__ import annotations

import html
import json
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOKS = {"NZ's $100k": ROOT / "docs" / "claude_portfolio.json", "NZ's shorts": ROOT / "docs" / "claude_short_portfolio.json"}

STATUS = {"G": "golden cross", "A": "approaching a golden cross", "D": "death cross", "d": "approaching a death cross"}


def _e(x) -> str:
    return html.escape(str(x))


def _pct(x, nd=1) -> str:
    return "–" if x is None else f"{x:+.{nd}f}%"


def watchlist_alerts(d: dict) -> list[str]:
    """One line per watched ticker that crossed today or is about to."""
    out = []
    allmap = d.get("all", {})
    rows = {r["ticker"]: r for r in d.get("rows", [])}
    deaths = {r["ticker"]: r for r in d.get("death_rows", [])}
    for t in dict.fromkeys(d.get("watchlist_file", [])):
        a = allmap.get(t)
        if not a or a[3] not in STATUS:
            continue
        r = rows.get(t) or deaths.get(t) or {}
        when = ""
        if r.get("days_since_cross") is not None and a[3] in "GD":
            when = "today" if r["days_since_cross"] == 0 else f"{r['days_since_cross']} days ago"
        elif r.get("est_days_to_cross") is not None:
            when = f"about {max(1, round(r['est_days_to_cross']))} trading days away"
        if a[3] in "GD" and r.get("days_since_cross", 0) > 1:
            continue  # only fresh crosses are alerts; older ones are on the dashboard
        out.append(f"<b>{_e(t)}</b> {_e(a[0])}: {STATUS[a[3]]} {when} (price {a[1]})")
    return out


def _account(name: str, path: Path, d: dict, since: str) -> str:
    if not path.exists():
        return ""
    b = json.loads(path.read_text())
    short = b.get("kind") == "short"
    px = {r["ticker"]: r.get("price") for r in d.get("death_rows", []) + d.get("rows", [])}
    px.update({t: q.get("price") for t, q in d.get("quotes", {}).items() if q.get("price")})
    exposure = sum(p["shares"] * (px.get(t) or p.get("last_price") or p["cost"] / p["shares"]) for t, p in b["positions"].items())
    total = b["cash"] - exposure if short else b["cash"] + exposure
    ret = (total / b["start_cash"] - 1) * 100
    spy_ret = (px["SPY"] / b["spy_start"] - 1) * 100 if px.get("SPY") and b.get("spy_start") else None
    trades = [t for t in b["trades"] if t["date"] >= since]
    lines = [f"<h3>{_e(name)}: ${total:,.0f} ({_pct(ret, 2)} since {b.get('started') or 'start'}; S&amp;P {_pct(spy_ret, 2)})</h3>"]
    if trades:
        lines.append("<table><tr><th>Date</th><th>Trade</th><th>Ticker</th><th>Price</th><th>Amount</th><th>Reason</th></tr>")
        for t in trades:
            pnl = f" ({t['pnl']:+,.0f})" if t.get("pnl") is not None else ""
            lines.append(f"<tr><td>{_e(t['date'])}</td><td>{_e(t['side'])}{' (stop)' if t.get('stopped') else ''}</td>"
                         f"<td><b>{_e(t['ticker'])}</b></td><td class=num>{t['price']:,.2f}</td>"
                         f"<td class=num>${t['value']:,.0f}{_e(pnl)}</td><td>{_e(t.get('reason', ''))}</td></tr>")
        lines.append("</table>")
    else:
        lines.append('<p class="note">No trades since the last briefing.</p>')
    held = ", ".join(f"{t} {p['shares'] * (px.get(t) or p['cost'] / p['shares']) / total * 100:.0f}%"
                     for t, p in sorted(b["positions"].items())) if total > 0 else ""
    lines.append(f'<p class="note">{"Short" if short else "Holding"}: {_e(held) or "nothing"}.'
                 f'{" Cash " + format(b["cash"] / total * 100, ".0f") + "%." if not short and total > 0 else ""}</p>')
    if b.get("notes"):
        lines.append(f'<p class="note"><i>Trader\'s note ({_e(b["notes"][-1]["date"])}): {_e(b["notes"][-1]["text"])}</i></p>')
    return "".join(lines)


def morning(d: dict, url: str | None = None) -> str:
    """HTML block for the top of the pre-open email."""
    today = date.fromisoformat(d.get("data_date") or date.today().isoformat())
    since = (today - timedelta(days=3 if today.weekday() == 0 else 1)).isoformat()  # Monday covers the weekend
    br = d.get("breadth") or {}
    above = (br.get("above200") or [None])[-1]
    g_today = sum(1 for r in d.get("rows", []) if r.get("status") == "crossed" and r.get("days_since_cross") == 0 and not r.get("is_index"))
    a_n = sum(1 for r in d.get("rows", []) if r.get("status") == "approaching" and not r.get("is_index"))
    d_today = sum(1 for r in d.get("death_rows", []) if r.get("status") == "crossed" and r.get("days_since_cross") == 0)
    secs = sorted(d.get("sectors", []), key=lambda s: s.get("vs_spy_3m") or 0)
    parts = ['<div style="border:1px solid #d6c7a1;border-radius:6px;padding:10px 14px;margin:10px 0 18px;background:#fbf8f1">',
             "<h2 style=\"margin-top:4px\">Morning briefing</h2>",
             "<p>", f"<b>Market:</b> the S&amp;P 500 is {'above' if d.get('spy_above200') else 'below'} its 200-day average; "
             f"{'–' if above is None else f'{above:.0f}%'} of stocks are above theirs. "
             f"{g_today} new golden crosses and {d_today} new death crosses at the last close; {a_n} stocks approaching a golden cross.",
             "</p>"]
    if secs:
        fmt = lambda ss: ", ".join(_e(x["name"]) + " " + _pct(x["vs_spy_3m"]) for x in ss)
        parts.append(f"<p><b>Sectors, last 3 months vs the S&amp;P:</b> leading {fmt(secs[::-1][:3])}; lagging {fmt(secs[:3])}.</p>")
    alerts = watchlist_alerts(d)
    parts.append("<p><b>Your watchlist:</b> " + ("<br>".join(alerts) if alerts else
                 ("nothing new." if d.get("watchlist_file") else "empty. Star stocks on the dashboard to add them.")) + "</p>")
    if d.get("stops_today"):
        parts.append("<p><b>Stop-losses triggered:</b><br>" + "<br>".join(_e(s) for s in d["stops_today"]) + "</p>")
    for name, path in BOOKS.items():
        parts.append(_account(name, path, d, since))
    if url:
        parts.append(f'<p><a href="{_e(url)}">Open the dashboard</a></p>')
    parts.append('<p class="note">Paper trading with simulated money. Not investment advice.</p></div>')
    return "".join(parts)


def alerts_block(d: dict) -> str:
    """Watchlist alerts (and stop-losses) for the midday and pre-close emails; empty if nothing happened."""
    alerts = watchlist_alerts(d)
    stops = d.get("stops_today") or []
    if not alerts and not stops:
        return ""
    body = ""
    if alerts:
        body += "<p><b>Watchlist alert:</b><br>" + "<br>".join(alerts) + "</p>"
    if stops:
        body += "<p><b>Stop-losses triggered:</b><br>" + "<br>".join(_e(s) for s in stops) + "</p>"
    return f'<div style="border:1px solid #d6c7a1;border-radius:6px;padding:8px 12px;margin:10px 0;background:#fbf8f1">{body}</div>'
