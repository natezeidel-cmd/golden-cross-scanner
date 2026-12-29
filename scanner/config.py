"""Settings. Every value can be overridden with an environment variable of the same name."""
import os


def _f(name, default):
    return float(os.environ.get(name, default))


def _i(name, default):
    return int(os.environ.get(name, default))


FAST_MA = _i("FAST_MA", 50)
SLOW_MA = _i("SLOW_MA", 200)

# "Approaching": fast MA below slow MA, within this % of it, and the gap narrowing.
APPROACH_PCT = _f("APPROACH_PCT", 1.0)
# How many trading days back the gap trend is measured over.
TREND_DAYS = _i("TREND_DAYS", 5)
# "Recently crossed": the cross happened within this many trading days and the fast MA is still above.
RECENT_DAYS = _i("RECENT_DAYS", 5)

# Trading costs used by the paper portfolios, backtest and the NZ accounts: a cost per trade
# (spread + slippage, % of the trade, charged when opening and again when closing) and the
# yearly fee for borrowing shares to sell short.
COST_PCT = _f("COST_PCT", 0.10)
BORROW_PCT_YR = _f("BORROW_PCT_YR", 3.0)

# Noise filters for individual stocks (indexes and ETFs in WATCHLIST are never filtered).
MIN_PRICE = _f("MIN_PRICE", 1.0)
MIN_AVG_VOLUME = _f("MIN_AVG_VOLUME", 100_000)

# Max rows per table in the email; the full lists are always in the attached CSV.
MAX_ROWS = _i("MAX_ROWS", 250)

DOWNLOAD_CHUNK = _i("DOWNLOAD_CHUNK", 200)

# The indexes themselves, plus the ETFs that track them and the sector ETFs.
WATCHLIST = {
    "^GSPC": "S&P 500 Index",
    "^NDX": "Nasdaq-100 Index",
    "^IXIC": "NASDAQ Composite",
    "^DJI": "Dow Jones Industrial Average",
    "^RUT": "Russell 2000 Index",
    "^RUI": "Russell 1000 Index",
    "^GSPTSE": "S&P/TSX Composite",
    "SPY": "SPDR S&P 500 ETF",
    "QQQ": "Invesco QQQ (Nasdaq-100)",
    "DIA": "SPDR Dow Jones ETF",
    "IWM": "iShares Russell 2000 ETF",
    "MDY": "SPDR S&P MidCap 400 ETF",
    "XIU.TO": "iShares S&P/TSX 60 ETF",
    "XLK": "Technology Select Sector",
    "XLF": "Financial Select Sector",
    "XLV": "Health Care Select Sector",
    "XLE": "Energy Select Sector",
    "XLY": "Consumer Discretionary Select Sector",
    "XLP": "Consumer Staples Select Sector",
    "XLI": "Industrial Select Sector",
    "XLB": "Materials Select Sector",
    "XLU": "Utilities Select Sector",
    "XLRE": "Real Estate Select Sector",
    "XLC": "Communication Services Select Sector",
}
