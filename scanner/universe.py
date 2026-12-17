"""Builds the list of tickers to scan from public index-membership sources.

Each source is fetched fresh every run. If a source fails, the last good copy saved in
data/universe.json is used instead, so one broken page never stops the scan.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
from pathlib import Path

import pandas as pd
import requests

log = logging.getLogger(__name__)

CACHE = Path(__file__).resolve().parent.parent / "data" / "universe.json"
UA = {"User-Agent": "Mozilla/5.0 (golden-cross-scanner)"}


def _get(url: str) -> str:
    r = requests.get(url, headers=UA, timeout=60)
    r.raise_for_status()
    return r.text


def _wiki_table(url: str, symbol_cols=("Symbol", "Ticker")) -> pd.DataFrame:
    for t in pd.read_html(io.StringIO(_get(url))):
        cols = [str(c) for c in t.columns]
        t.columns = cols
        for c in symbol_cols:
            if c in cols:
                return t.rename(columns={c: "symbol"})
    raise ValueError(f"no symbol table at {url}")


def _us(sym: str) -> str:
    return str(sym).strip().upper().replace(".", "-").replace("/", "-")


def _name_col(df: pd.DataFrame) -> str | None:
    for c in ("Security", "Company", "Company Name", "Name"):
        if c in df.columns:
            return c
    return None


def _from_wiki(url: str, to_yahoo) -> dict[str, str]:
    df = _wiki_table(url)
    nc = _name_col(df)
    out = {}
    for _, row in df.iterrows():
        sym = str(row["symbol"]).strip()
        if not sym or sym == "nan":
            continue
        out[to_yahoo(sym)] = str(row[nc]) if nc else ""
    return out


def sp500():
    return _from_wiki("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", _us)


def tsx60():
    def to_yahoo(sym):
        sym = re.sub(r"\.TO$", "", str(sym).strip().upper())
        return sym.replace(".", "-") + ".TO"
    return _from_wiki("https://en.wikipedia.org/wiki/S%26P/TSX_60", to_yahoo)


_JUNK = re.compile(r"\b(warrants?|rights?|units?|notes? due|debentures?|preferred|depositary shares? each)\b", re.I)


def _symdir(url: str, sym_col: str) -> dict[str, str]:
    out = {}
    for row in csv.DictReader(io.StringIO(_get(url)), delimiter="|"):
        sym = (row.get(sym_col) or "").strip()
        if not sym or sym.startswith("File Creation Time") or "$" in sym:
            continue
        if row.get("Test Issue") == "Y" or row.get("ETF") == "Y":
            continue
        name = (row.get("Security Name") or "").strip()
        if _JUNK.search(name):
            continue
        out[_us(sym)] = name
    return out


def nasdaq_listed():
    out = _symdir("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", "Symbol")
    if len(out) < 2000:
        raise ValueError(f"NASDAQ list looks incomplete ({len(out)})")
    return out


def nyse_listed():
    """NYSE, NYSE American and other non-NASDAQ US listings (together with NASDAQ this covers the Russell 2000)."""
    out = _symdir("https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt", "ACT Symbol")
    if len(out) < 1500:
        raise ValueError(f"NYSE list looks incomplete ({len(out)})")
    return out


# ---- Lists used only to label index membership (every member is already scanned above) ----

_SUFFIX = re.compile(r"\b(inc|incorporated|corp|corporation|co|company|plc|ltd|limited|holdings?|group|the|class [a-z]|"
                     r"common stock|capital stock|common shares?|ordinary shares?|american depositary shares?|n ?v|s ?a|ag|se)\b")


def _norm(name: str) -> str:
    name = re.sub(r"[^a-z0-9 ]", " ", name.lower().replace("&", " and "))
    return " ".join(_SUFFIX.sub(" ", name).split())


def _navbox_names(url: str, title: str) -> list[str]:
    """Company links from a Wikipedia navbox (the pages no longer have ticker tables)."""
    from lxml import html as lh
    doc = lh.fromstring(_get(url))
    for box in doc.xpath('//*[contains(concat(" ", @class, " "), " navbox ")]'):
        heading = " ".join(" ".join(box.xpath('.//*[contains(@class, "navbox-title")]//text()')).split())
        if title.lower() in heading.lower():
            names = [a.text_content().strip() for a in box.xpath('.//td[contains(@class, "navbox-list")]//a')]
            return [n for n in names if n]
    raise ValueError(f"navbox '{title}' not found")


_ALIASES = {"MicroStrategy": "Strategy", "Disney": "Walt Disney", "O'Reilly Auto Parts": "O'Reilly Automotive"}


def _match_names(names: list[str], pool: dict[str, str]) -> dict[str, str]:
    by_norm: dict[str, list[str]] = {}
    for t, n in pool.items():
        by_norm.setdefault(_norm(n), []).append(t)
    out = {}
    for name in names:
        if name.isupper() and _us(name) in pool:  # navboxes sometimes use the ticker, e.g. "AMD"
            out[_us(name)] = name
            continue
        name = _ALIASES.get(name, name)
        key = _norm(name)
        if not key:
            continue
        hits = by_norm.get(key) or [t for n, ts in by_norm.items() if n.startswith(key + " ") for t in ts]
        for t in hits[:3]:
            out[t] = name
    return out


def nasdaq100(pool):
    names = _navbox_names("https://en.wikipedia.org/wiki/Nasdaq-100", "NASDAQ-100 companies")
    out = _match_names(names, pool)
    if len(out) < 80:
        raise ValueError(f"matched only {len(out)} Nasdaq-100 names")
    return out


def dow30(pool):
    names = _navbox_names("https://en.wikipedia.org/wiki/Dow_Jones_Industrial_Average", "Components of the Dow Jones")
    out = _match_names(names, pool)
    if len(out) < 25:
        raise ValueError(f"matched only {len(out)} Dow names")
    return out


def russell2000(pool=None):
    url = ("https://www.ishares.com/us/products/239710/ishares-russell-2000-etf/"
           "1467271812596.ajax?fileType=csv&fileName=IWM_holdings&dataType=fund")
    lines = _get(url).splitlines()
    start = next((i for i, l in enumerate(lines) if l.startswith("Ticker,")), None)
    if start is None:
        raise ValueError("iShares did not return the holdings file")
    out = {}
    for row in csv.DictReader(lines[start:]):
        t = (row.get("Ticker") or "").strip()
        if (row.get("Asset Class") or "").strip() == "Equity" and t and t != "-":
            out[_us(t)] = (row.get("Name") or "").strip()
    if len(out) < 1000:
        raise ValueError(f"Russell 2000 list looks incomplete ({len(out)})")
    return out


SOURCES = {          # scanned
    "S&P 500": sp500,
    "TSX 60": tsx60,
    "NASDAQ": nasdaq_listed,
    "NYSE": nyse_listed,
}
LABELS = {           # membership labels only
    "Nasdaq-100": nasdaq100,
    "Dow 30": dow30,
    "Russell 2000": russell2000,
}


_NAME_JUNK = re.compile(r"\s*(-\s*)?(class [a-z] )?(common stock|common shares|common|ordinary shares|"
                        r"american depositary shares.*|capital stock|subordinate voting shares)\b.*$", re.I)


def clean_name(name: str) -> str:
    return _NAME_JUNK.sub("", name).strip(" -,") or name


def load() -> tuple[dict[str, dict], list[str]]:
    """Return ({ticker: {"name":..., "indexes":[...]}}, [warnings])."""
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    warnings = []
    fresh = {}
    pool: dict[str, str] = {}
    for label, fn in list(SOURCES.items()) + list(LABELS.items()):
        try:
            fresh[label] = fn() if label in SOURCES else fn(pool)
            log.info("%s: %d tickers", label, len(fresh[label]))
        except Exception as e:  # noqa: BLE001
            if label in cache:
                fresh[label] = cache[label]
                msg = f"{label}: live list unavailable ({e}); used saved list of {len(cache[label])}."
            else:
                msg = f"{label}: list unavailable ({e}); skipped."
            log.warning(msg)
            if label in SOURCES:  # label-only lists don't change what gets scanned, so keep them out of the email
                warnings.append(msg)
        if label in SOURCES:
            for t, n in fresh.get(label, {}).items():
                pool.setdefault(t, n)

    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(fresh, indent=0, sort_keys=True))

    merged: dict[str, dict] = {}
    for label in list(SOURCES) + list(LABELS):
        for t, name in fresh.get(label, {}).items():
            if label in LABELS and t not in merged:
                continue  # label lists never add tickers on their own
            name = clean_name(name)
            e = merged.setdefault(t, {"name": name, "indexes": []})
            if not e["name"] and name:
                e["name"] = name
            e["indexes"].append(label)
    return merged, warnings
