"""FRED DTB3 (risk-free) and Ken French daily factors — both free.

FRED: uses the API when ``FRED_API_KEY`` is set, otherwise the keyless public CSV download.
"""

from __future__ import annotations

import io
import zipfile

import pandas as pd

from stock_agent.data.sources.http import get

FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3"
FRED_API = "https://api.stlouisfed.org/fred/series/observations?series_id=DTB3&file_type=json&api_key={key}"
FRENCH_BASE = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
FF5_ZIP = "F-F_Research_Data_5_Factors_2x3_daily_CSV.zip"
MOM_ZIP = "F-F_Momentum_Factor_daily_CSV.zip"
TRADING_DAYS = 252


def rf_daily_from_dtb3(dtb3_pct: pd.Series) -> pd.Series:
    """(1 + DTB3/100)^(1/252) − 1. DTB3 is quoted on a discount basis; approximation documented."""
    return (1 + dtb3_pct / 100.0) ** (1 / TRADING_DAYS) - 1


def parse_dtb3_csv(text: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text))
    df.columns = ["date", "dtb3"]
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df["dtb3"] = pd.to_numeric(df["dtb3"], errors="coerce")
    df = df.dropna().reset_index(drop=True)
    df["rf_daily"] = rf_daily_from_dtb3(df["dtb3"])
    return df


def fetch_dtb3(api_key: str | None = None) -> pd.DataFrame:
    if api_key:
        obs = get(FRED_API.format(key=api_key)).json()["observations"]
        text = "date,DTB3\n" + "\n".join(
            f"{o['date']},{o['value'] if o['value'] != '.' else ''}" for o in obs
        )
        return parse_dtb3_csv(text)
    return parse_dtb3_csv(get(FRED_CSV).text)


def parse_french_csv(text: str) -> pd.DataFrame:
    """Parse the daily section of a Ken French CSV (header line then YYYYMMDD rows)."""
    lines = text.replace("\r", "").split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.strip()[:1] == "," or ln.startswith(" ,"))
    header = [h.strip().lower().replace("-", "_") for h in lines[start].split(",")]
    header[0] = "date"
    rows: list[list[str]] = []
    for ln in lines[start + 1 :]:
        parts = [p.strip() for p in ln.split(",")]
        if len(parts) != len(header) or not parts[0].isdigit() or len(parts[0]) != 8:
            if rows:
                break
            continue
        rows.append(parts)
    df = pd.DataFrame(rows, columns=header)
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d").dt.date
    for c in header[1:]:
        df[c] = pd.to_numeric(df[c]) / 100.0
    return df


def _zip_text(name: str) -> str:
    content = get(FRENCH_BASE + name, timeout=120).content
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        return z.read(z.namelist()[0]).decode("latin1")


def fetch_french_factors() -> pd.DataFrame:
    ff5 = parse_french_csv(_zip_text(FF5_ZIP))
    mom = parse_french_csv(_zip_text(MOM_ZIP))
    mom = mom.rename(columns={mom.columns[1]: "mom"})
    df = ff5.merge(mom[["date", "mom"]], on="date", how="inner")
    return df[["date", "mkt_rf", "smb", "hml", "rmw", "cma", "mom", "rf"]]


FRED_SERIES_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"


def parse_fred_csv(series: str, text: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text))
    df.columns = ["date", "value"]
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna().reset_index(drop=True)
    df.insert(0, "series", series)
    return df


def fetch_fred_series(series: str) -> pd.DataFrame:
    """Any FRED series as (series, date, value), keyless CSV endpoint."""
    return parse_fred_csv(series, get(FRED_SERIES_CSV.format(series=series)).text)
