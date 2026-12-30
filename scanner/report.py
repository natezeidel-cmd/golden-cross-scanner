"""Builds the HTML email and CSV attachment."""
from __future__ import annotations

import html
import io

import pandas as pd

from . import config
from .signals import BEST_HELP, TAG_HELP

SLOT_TITLES = {
    "pre-open": "Before the open",
    "midday": "Midday",
    "pre-close": "Before the close",
    "manual": "Manual run",
}

CSS = """
body{font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;color:#1a1a1a;max-width:900px}
h2{margin:24px 0 6px;font-size:18px} h3{margin:18px 0 6px;font-size:15px}
p.note{color:#555;font-size:13px;margin:4px 0 10px}
table{border-collapse:collapse;font-size:13px;width:100%}
th{background:#f2f4f7;text-align:left;padding:6px 8px;border-bottom:1px solid #d0d5dd}
td{padding:5px 8px;border-bottom:1px solid #eaecf0}
td.num{text-align:right;font-variant-numeric:tabular-nums}
.tag{display:inline-block;padding:1px 6px;border-radius:4px;font-size:11px;font-weight:600}
.today{background:#dcfae6;color:#067647} .soon{background:#fef0c7;color:#93370d}
.t-best{background:#fef3c7;color:#92400e;border:1px solid #f59e0b} .t-strong{background:#dbeafe;color:#1e40af} .t-recovery{background:#ede9fe;color:#5b21b6} .t-weak{background:#f2f4f7;color:#667085}
.warn{background:#fef3f2;border:1px solid #fecdca;padding:8px 10px;font-size:13px;border-radius:6px}
a{color:#175cd3;text-decoration:none}
"""


def _tags(r) -> str:
    tags = r.get("tags") if hasattr(r, "get") else None
    if not isinstance(tags, (list, tuple)):
        return ""
    best = ' <span class="tag t-best">Best setup</span>' if r.get("best_setup") is True else ""
    return best + "".join(f' <span class="tag t-{t.lower()}">{t}</span>' for t in tags)


def _links(t: str) -> str:
    y = f'<a href="https://finance.yahoo.com/quote/{html.escape(t)}">{html.escape(t)}</a>'
    if t.startswith("^") or "." in t:
        return y
    return y + f' <a href="https://finviz.com/quote.ashx?t={html.escape(t)}" style="font-size:11px">fv</a>'


def _fmt_vol(v):
    if v is None or pd.isna(v):
        return ""
    for unit, div in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if v >= div:
            return f"{v / div:.1f}{unit}"
    return f"{v:.0f}"


def _crossed_table(df: pd.DataFrame, limit: int) -> str:
    rows = []
    for _, r in df.head(limit).iterrows():
        tag = '<span class="tag today">today</span>' if r.days_since_cross == 0 else f"{int(r.days_since_cross)}d ago"
        rows.append(
            f"<tr><td>{_links(r.ticker)}{_tags(r)}</td><td>{html.escape(str(r.name_)[:40])}</td>"
            f"<td>{html.escape(r.indexes)}</td><td>{r.cross_date}</td><td>{tag}</td>"
            f"<td class=num>{r.price:,.2f}</td><td class=num>+{r.gap_pct:.2f}%</td>"
            f"<td class=num>{_fmt_vol(r.avg_volume)}</td></tr>"
        )
    return ("<table><tr><th>Ticker</th><th>Name</th><th>Index</th><th>Cross date</th><th>When</th>"
            f"<th>Price</th><th>{config.FAST_MA} vs {config.SLOW_MA}</th><th>Avg vol</th></tr>"
            + "".join(rows) + "</table>")


def _approach_table(df: pd.DataFrame, limit: int) -> str:
    rows = []
    for _, r in df.head(limit).iterrows():
        est = r.est_days_to_cross
        if est <= 3:
            est_s = f'<span class="tag soon">~{max(est, 0.5):.0f}d</span>' if est >= 0.5 else '<span class="tag soon">&lt;1d</span>'
        else:
            est_s = f"~{est:.0f}d"
        rows.append(
            f"<tr><td>{_links(r.ticker)}{_tags(r)}</td><td>{html.escape(str(r.name_)[:40])}</td>"
            f"<td>{html.escape(r.indexes)}</td><td class=num>{r.gap_pct:.2f}%</td>"
            f"<td class=num>+{r.gap_change_pct:.2f}%</td><td>{est_s}</td>"
            f"<td class=num>{r.price:,.2f}</td><td class=num>{_fmt_vol(r.avg_volume)}</td></tr>"
        )
    return ("<table><tr><th>Ticker</th><th>Name</th><th>Index</th><th>Gap now</th>"
            f"<th>Closed in {config.TREND_DAYS}d</th><th>Est. cross</th><th>Price</th><th>Avg vol</th></tr>"
            + "".join(rows) + "</table>")


def _section(title: str, df: pd.DataFrame, kind: str, empty: str, limit: int) -> str:
    out = f"<h3>{title} ({len(df)})</h3>"
    if df.empty:
        return out + f'<p class="note">{empty}</p>'
    if len(df) > limit:
        out += f'<p class="note">Showing the top {limit}; all {len(df)} are in the attached files.</p>'
    return out + (_crossed_table(df, limit) if kind == "crossed" else _approach_table(df, limit))


def build(results: pd.DataFrame, slot: str, run_time: str, stats: dict, warnings: list[str], limit: int | None = None):
    """Return (subject, html_body, csv_bytes). limit = max rows per table (default config.MAX_ROWS)."""
    limit = limit or config.MAX_ROWS
    crossed = results[results.status == "crossed"].sort_values(["days_since_cross", "avg_volume"], ascending=[True, False])
    approaching = results[results.status == "approaching"].sort_values("est_days_to_cross")

    idx_c = crossed[crossed.is_watchlist]
    idx_a = approaching[approaching.is_watchlist]
    stk_c = crossed[~crossed.is_watchlist]
    stk_a = approaching[~approaching.is_watchlist]
    today_n = int((crossed.days_since_cross == 0).sum())

    subject = (f"Golden cross scan ({SLOT_TITLES.get(slot, slot)}): "
               f"{len(crossed)} crossed{f' ({today_n} today)' if today_n else ''}, {len(approaching)} approaching")

    parts = [f"<html><head><style>{CSS}</style></head><body>",
             f"<h2>Golden cross scan: {SLOT_TITLES.get(slot, slot)}</h2>",
             f'<p class="note">{html.escape(run_time)}. {stats["scanned"]:,} tickers scanned '
             f'({stats["filtered"]:,} skipped by price/volume filter, {stats["no_data"]:,} without enough data). '
             f'Golden cross = {config.FAST_MA}-day SMA crossing above the {config.SLOW_MA}-day SMA. '
             f'Approaching = within {config.APPROACH_PCT:g}% and the gap narrowing over {config.TREND_DAYS} days. '
             f'Recent = crossed within {config.RECENT_DAYS} trading days. '
             'During market hours today\'s price counts as today\'s close, so intraday crosses can still reverse by 4pm.</p>']
    parts.append('<p class="note"><b>Tags</b> (from a 10-year study of ~3,600 large-cap golden crosses): '
                 + " ".join(f'<span class="tag t-{t.lower()}">{t}</span> {html.escape(h)}' for t, h in TAG_HELP.items())
                 + f' <span class="tag t-best">Best setup</span> {html.escape(BEST_HELP)}</p>')
    if warnings:
        parts.append('<div class="warn">' + "<br>".join(html.escape(w) for w in warnings) + "</div>")

    parts.append("<h2>Indexes &amp; ETFs</h2>")
    parts.append(_section("Recently crossed", idx_c, "crossed", "None of the tracked indexes crossed recently.", limit))
    parts.append(_section("Approaching a cross", idx_a, "approaching", "None of the tracked indexes are close to a cross.", limit))
    parts.append("<h2>Stocks</h2>")
    parts.append(_section("Approaching a cross", stk_a, "approaching", "No stocks are close to a cross.", limit))
    parts.append(_section("Recently crossed", stk_c, "crossed", "No stocks crossed recently.", limit))
    parts.append('<p class="note">Est. cross is a straight-line projection of the recent gap trend, not a prediction. '
                 "Not investment advice.</p></body></html>")

    buf = io.StringIO()
    cols = ["ticker", "name_", "indexes", "status", "cross_date", "days_since_cross", "est_days_to_cross",
            "price", "fast_ma", "slow_ma", "gap_pct", "gap_change_pct", "avg_volume", "date", "tags", "best_setup", "rs_3m",
            "slope50_10d", "px_vs_200", "depth_below", "off_52w_high"]
    both = pd.concat([crossed, approaching]).reindex(columns=cols)
    both["tags"] = both["tags"].apply(lambda t: " ".join(t) if isinstance(t, (list, tuple)) else "")
    both.rename(columns={"name_": "name"}).round(4).to_csv(buf, index=False)
    return subject, "".join(parts), buf.getvalue().encode()
