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


def nasdaq100():
    return _from_wiki("https://en.wikipedia.org/wiki/Nasdaq-100", _us)


def dow30():
    return _from_wiki("https://en.wikipedia.org/wiki/Dow_Jones_Industrial_Average", _us)


def tsx60():
    def to_yahoo(sym):
        sym = re.sub(r"\.TO$", "", str(sym).strip().upper())
        return sym.replace(".", "-") + ".TO"
    return _from_wiki("https://en.wikipedia.org/wiki/S%26P/TSX_60", to_yahoo)


def russell2000():
    url = ("https://www.ishares.com/us/products/239710/ishares-russell-2000-etf/"
           "1467271812596.ajax?fileType=csv&fileName=IWM_holdings&dataType=fund")
    text = _get(url)
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith("Ticker,"))
    out = {}
    for row in csv.DictReader(lines[start:]):
        if (row.get("Asset Class") or "").strip() != "Equity":
            continue
        t = (row.get("Ticker") or "").strip()
        if t and t != "-":
            out[_us(t)] = (row.get("Name") or "").strip()
    if len(out) < 1000:
        raise ValueError(f"Russell 2000 list looks incomplete ({len(out)})")
    return out


_JUNK = re.compile(r"\b(warrants?|rights?|units?|notes? due|debentures?)\b", re.I)


def nasdaq_composite():
    text = _get("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt")
    out = {}
    for row in csv.DictReader(io.StringIO(text), delimiter="|"):
        sym = (row.get("Symbol") or "").strip()
        if not sym or sym.startswith("File Creation Time"):
            continue
        if row.get("Test Issue") == "Y" or row.get("ETF") == "Y":
            continue
        name = (row.get("Security Name") or "").strip()
        if _JUNK.search(name):
            continue
        out[_us(sym)] = name
    if len(out) < 2000:
        raise ValueError(f"NASDAQ list looks incomplete ({len(out)})")
    return out


SOURCES = {
    "S&P 500": sp500,
    "Nasdaq-100": nasdaq100,
    "Dow 30": dow30,
    "TSX 60": tsx60,
    "Russell 2000": russell2000,
    "NASDAQ": nasdaq_composite,
}


def load() -> tuple[dict[str, dict], list[str]]:
    """Return ({ticker: {"name":..., "indexes":[...]}}, [warnings])."""
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    warnings = []
    fresh = {}
    for label, fn in SOURCES.items():
        try:
            fresh[label] = fn()
            log.info("%s: %d tickers", label, len(fresh[label]))
        except Exception as e:  # noqa: BLE001
            if label in cache:
                fresh[label] = cache[label]
                warnings.append(f"{label}: live list unavailable ({e}); used saved list of {len(cache[label])}.")
            else:
                warnings.append(f"{label}: list unavailable ({e}); skipped.")
            log.warning(warnings[-1])

    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(fresh, indent=0, sort_keys=True))

    merged: dict[str, dict] = {}
    for label, members in fresh.items():
        for t, name in members.items():
            e = merged.setdefault(t, {"name": name, "indexes": []})
            if not e["name"] and name:
                e["name"] = name
            e["indexes"].append(label)
    return merged, warnings
