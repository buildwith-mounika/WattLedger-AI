
from pathlib import Path
from datetime import datetime
import hashlib
import hmac
import os
import secrets
import numpy as np
import pandas as pd
import sqlalchemy as sa
from xgboost import XGBRegressor
from energy import features, prepare

ROOT=Path(__file__).resolve().parent
META=sa.MetaData()
C=sa.Column
S=sa.String
I=sa.Integer
F=sa.Float
DT=sa.DateTime
def table(name,*cols):
    return sa.Table(name,META,*cols)
buildings=table("buildings",C("name",S(80),primary_key=True),C("window_size",I,nullable=False),C("sigma",F,nullable=False))
users=table("accounts",C("name",S(64),primary_key=True),C("secret",S(160),nullable=False),C("role",S(16)),C("building",S(80)),C("enabled",sa.Boolean))
obs=table("observations",C("building",S(80),primary_key=True),C("timestamp",DT,primary_key=True),C("kwh",F,nullable=False),C("temp_c",F),C("occupancy",F))
runs=table("model_runs",
           C("id",I,primary_key=True),
           C("building",S(80),index=True),
           C("created",DT),
           C("cutoff",DT),
           C("training_rows",I),
           C("test_rows",I),
           C("mae",F),
           C("baseline",F),
           C("weights",sa.LargeBinary))
pred=table("forecasts",C("id",I,primary_key=True),C("building",S(80),index=True),C("timestamp",DT),C("run_id",I),C("kind",S(16)),C("issued",DT),C("estimate",F),C("low",F),C("high",F),C("actual",F),C("signal",S(20)),C("status",S(16)),C("note",S(500)),C("reviewer",S(64)),sa.UniqueConstraint("run_id","kind","timestamp"))
def engine():
    (ROOT/"state").mkdir(exist_ok=True)
    url=os.getenv("WATT_DATABASE_URL")
    if not url and (ROOT/"database.url").exists():
        url=(ROOT/"database.url").read_text().strip()
    return sa.create_engine(url or f"sqlite:///{ROOT/'state'/'wattledger.db'}",pool_pre_ping=True)

def secret(password,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+"."+hashlib.pbkdf2_hmac("sha256",password.encode(),salt.encode(),240000).hex()
def account(c,name,password,role,building=None):
    if not name.strip() or len(name)>64 or len(password)<5:
        raise ValueError("Use a username up to 64 characters and a password of at least 5 characters.")
    c.execute(users.insert().values(name=name.strip(),secret=secret(password),role=role,building=building,enabled=True))
def login(c,name,password):
    row=c.execute(sa.select(users).where(users.c.name==name,users.c.enabled==True)).mappings().first()
    return bool(row and hmac.compare_digest(row["secret"],secret(password,row["secret"].split(".")[0])))
def records(c,q):
    return pd.read_sql(q,c)
def readings(c,b):
    return records(c,sa.select(obs).where(obs.c.building==b).order_by(obs.c.timestamp))
def lock(c,b):
    if c.dialect.name == "sqlite":
        # Acquire the SQLite writer lock before checking for existing intervals.
        c.execute(buildings.update().where(buildings.c.name==b).values(sigma=buildings.c.sigma))
    return c.execute(sa.select(buildings).where(buildings.c.name==b).with_for_update()).mappings().one()
def classify(actual,lo,hi):
    if lo is None:
        return "Warming up"
    return "High usage" if actual>hi else "Low usage" if actual<lo else "In range"
def ingest(c,b,d):
    lock(c,b)
    existing=set(c.scalars(sa.select(obs.c.timestamp).where(obs.c.building==b)))
    fresh=d[~d.timestamp.isin(existing)]
    if len(fresh):
        rows=fresh.astype(object).where(pd.notnull(fresh),None).to_dict("records")
        for row in rows:
            row.update(building=b,timestamp=row["timestamp"].to_pydatetime())
        c.execute(obs.insert(),rows)
    pending=c.execute(sa.select(pred).where(pred.c.building==b,pred.c.kind=="Issued",pred.c.actual.is_(None))).mappings().all()
    actuals=d.set_index("timestamp").kwh
    for p in pending:
        if p["timestamp"] in actuals.index:
            val=float(c.scalar(sa.select(obs.c.kwh).where(obs.c.building==b,obs.c.timestamp==p["timestamp"])))
            signal=classify(val,p["low"],p["high"])
            c.execute(pred.update().where(pred.c.id==p["id"]).values(actual=val,signal=signal,status="Open" if "usage" in signal else ""))
    return len(fresh)
def fit(c,b):
    cfg=lock(c,b)
    x,y=features(readings(c,b))
    good=y.notna() & x.lag_24.notna() & x.lag_1.notna()
    x,y=x[good],y[good]
    if len(x)<150:
        raise ValueError("Training needs 150 valid target hours with readings 1 and 24 hours earlier.")
    split=int(len(x)*0.8)
    model=XGBRegressor(n_estimators=100,max_depth=3,learning_rate=.06,objective="reg:squarederror",n_jobs=2,random_state=17)
    model.fit(x.iloc[:split],y.iloc[:split])
    test=x.iloc[split:]
    estimates=np.maximum(0,model.predict(test)).astype(float)
    truth=y.iloc[split:]
    residual=truth-estimates
    now=datetime.utcnow()
    rid=c.execute(runs.insert().values(building=b,created=now,cutoff=x.index[split-1].to_pydatetime(),training_rows=split,test_rows=len(test),mae=float(abs(residual).mean()),baseline=float(abs(truth-test.lag_24).mean()),weights=bytes(model.get_booster().save_raw(raw_format="ubj")))).inserted_primary_key[0]
    roll=residual.shift(1).rolling(int(cfg["window_size"]))
    center=estimates+roll.mean()
    spread=roll.std()*cfg["sigma"]
    batch=[]
    for t,e,a,l,h in zip(test.index,estimates,truth,(center-spread).clip(lower=0),(center+spread).clip(lower=0)):
        l,h=(None,None) if pd.isna(l) else (float(l),float(h))
        signal=classify(a,l,h)
        batch.append(dict(building=b,timestamp=t.to_pydatetime(),run_id=rid,kind="Backtest",issued=now,estimate=float(e),actual=float(a),low=l,high=h,signal=signal,status="Open" if "usage" in signal else ""))
    c.execute(pred.insert(),batch)
    return rid
def latest(c,b):
    return c.execute(sa.select(*(k for k in runs.c if k.name!="weights")).where(runs.c.building==b).order_by(runs.c.id.desc()).limit(1)).mappings().first()
def issue(c,b):
    cfg=lock(c,b)
    r=latest(c,b)
    if not r:
        raise ValueError("Train a model for this building first.")
    x,_=features(readings(c,b),next_hour=True)
    target=x.index[-1].to_pydatetime()
    old=c.execute(sa.select(pred.c.id).where(pred.c.building==b,pred.c.timestamp==target,pred.c.kind=="Issued")).first()
    if old:
        return target
    model=XGBRegressor(n_jobs=2)
    model.load_model(bytearray(c.scalar(sa.select(runs.c.weights).where(runs.c.id==r["id"]))))
    est=max(0.,float(model.predict(x.tail(1))[0]))
    n=int(cfg["window_size"])
    q=sa.select(pred.c.actual-pred.c.estimate).where(pred.c.run_id==r["id"],pred.c.timestamp<target,pred.c.actual.is_not(None)).order_by(pred.c.timestamp.desc()).limit(n)
    errors=list(c.scalars(q))
    lo=hi=None
    if len(errors)==n:
        mid=est+np.mean(errors)
        spread=cfg["sigma"]*np.std(errors,ddof=1)
        lo,hi=max(0.,float(mid-spread)),max(0.,float(mid+spread))
    c.execute(pred.insert().values(building=b,timestamp=target,kind="Issued",run_id=r["id"],issued=datetime.utcnow(),estimate=est,low=lo,high=hi,signal="Awaiting meter",status=""))
    return target
def history(c,b,r):
    condition=(pred.c.kind=="Issued") | ((pred.c.kind=="Backtest") & (pred.c.run_id==r))
    df=records(c,sa.select(pred).where(pred.c.building==b,condition).order_by(pred.c.timestamp,pred.c.kind))
    # If a later backtest covers an issued forecast, show the original operational record.
    return df.drop_duplicates("timestamp",keep="last")
def initialize(e):
    META.create_all(e)
    with e.begin() as c:
        if c.scalar(sa.select(sa.func.count()).select_from(users)):
            return
        b="UCI residential appliances"
        c.execute(buildings.insert().values(name=b,window_size=48,sigma=2.0))
        account(c,"admin",os.getenv("WATT_ADMIN_PASSWORD","admin"),"Admin")
        account(c,"operator",os.getenv("WATT_OPERATOR_PASSWORD","operator123"),"Operator",b)
        d,_=prepare(pd.read_csv(ROOT/"data"/"uci_hourly.csv"))
        ingest(c,b,d)
        fit(c,b)
        issue(c,b)
