"""Import validation and causal, hourly energy features."""
from io import BytesIO
from zipfile import ZipFile
import numpy as np
import pandas as pd
import requests

SOURCE = "https://archive.ics.uci.edu/dataset/374/appliances+energy+prediction"
DOWNLOAD = "https://archive.ics.uci.edu/static/public/374/appliances+energy+prediction.zip"
COLS = ["timestamp", "kwh", "temp_c", "occupancy"]

def unpack(raw):
    if raw.startswith(b"PK"):
        with ZipFile(BytesIO(raw)) as z:
            member = z.getinfo("energydata_complete.csv")
            if member.file_size > 25_000_000:
                raise ValueError("Dataset exceeds 25 MB.")
            raw = z.read(member)
    return pd.read_csv(BytesIO(raw))

def fetch():
    with requests.get(DOWNLOAD, stream=True, timeout=(10, 45)) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > 25_000_000:
                raise ValueError("Download exceeded 25 MB.")
    return unpack(bytes(data))

def prepare(df):
    uci = {"date", "Appliances", "T_out"}.issubset(df)
    if uci:
        df = df.rename(columns={"date":"timestamp","Appliances":"kwh","T_out":"temp_c"})
    if not {"timestamp","kwh"}.issubset(df):
        raise ValueError("Required columns are timestamp and kwh, or the original UCI CSV headers.")
    data = df.reindex(columns=COLS).copy()
    data.timestamp = pd.to_datetime(data.timestamp, errors="coerce", format="mixed")
    if not pd.api.types.is_datetime64_dtype(data.timestamp):
        raise ValueError("Use timestamps in a single local timezone without UTC offsets.")
    for col in COLS[1:]:
        data[col] = pd.to_numeric(data[col], errors="coerce").replace([np.inf,-np.inf],np.nan)
    data.loc[data.occupancy < 0, "occupancy"] = np.nan
    step = "10min" if uci else "h"
    valid = data.timestamp.eq(data.timestamp.dt.floor(step)) & data.kwh.ge(0)
    clean = data[valid].drop_duplicates("timestamp",keep="first").sort_values("timestamp")
    stats = {"Input rows":len(data),"Invalid rows":int((~valid).sum()),"Duplicate timestamps":int(valid.sum()-len(clean))}
    if uci:
        hourly = clean.set_index("timestamp").resample("h")
        out = hourly.agg({"kwh":"sum","temp_c":"mean","occupancy":"mean"})
        count = hourly.kwh.count()
        stats["Incomplete hours omitted"] = int((count != 6).sum())
        clean = out[count == 6].reset_index()
        clean["kwh"] /= 1000
    if clean.empty:
        raise ValueError("No complete valid hourly readings.")
    stats["Valid hours"] = len(clean)
    return clean[COLS],stats

def features(readings, next_hour=False):
    d = readings.set_index("timestamp").sort_index()
    start,end=d.index.min(),d.index.max()
    if (end-start).days > 365*15:
        raise ValueError("Select a dataset spanning at most 15 years.")
    idx=pd.date_range(start,end + pd.Timedelta(hours=int(next_hour)),freq="h")
    d=d.reindex(idx)
    f=pd.DataFrame(index=idx)
    f["hour"]=idx.hour
    f["weekday"]=idx.dayofweek
    for lag in (1,2,24,168):
        f[f"lag_{lag}"]=d.kwh.shift(lag)
    f["mean_24"]=d.kwh.shift(1).rolling(24,min_periods=12).mean()
    f["prior_temp"]=d.temp_c.shift(1)
    f["prior_occupancy"]=d.occupancy.shift(1)
    return f.astype(float),d.kwh
