import html
import altair as alt
import streamlit as st
from energy import SOURCE, DOWNLOAD, fetch, prepare, unpack
from service import (ROOT, account, buildings, engine, fit, history, ingest, initialize,
                     issue, latest, login, pd, pred, readings, sa, secret, users)

st.set_page_config(page_title="WattLedger · Building energy",page_icon="⚡",layout="wide")
st.markdown("<style>"+(ROOT/"style.css").read_text()+"</style>",unsafe_allow_html=True)
BRAND='<div class="brand"><span class="mark">ϟ</span> WattLedger</div>'
def hero(title,subtitle):
    st.markdown(f"""<div class="hero"><svg viewBox="0 0 400 150" preserveAspectRatio="none" aria-hidden="true"><defs><pattern id="g" width="26" height="25" patternUnits="userSpaceOnUse"><path d="M26 0H0V25" fill="none" stroke="#79aa8f" stroke-width=".65"/></pattern></defs><rect width="400" height="150" fill="url(#g)"/><path d="M0 113L45 113 62 96 96 96 119 113 154 112 165 56 179 130 197 34 209 91 237 91 252 69 284 70 297 103 325 100 344 49 361 68 400 68" fill="none" stroke="#c3ed75" stroke-width="3"/></svg><h1>{html.escape(title)}</h1><p>{html.escape(subtitle)}</p></div>""",unsafe_allow_html=True)
@st.cache_resource
def database():
    db=engine()
    initialize(db)
    return db
try:
    db=database()
except sa.exc.SQLAlchemyError:
    st.error("Database connection or initialization failed. Check database.url and confirm that the configured database is running.")
    st.stop()

def action(fn,*args):
    try:
        with db.begin() as c:
            result=fn(c,*args)
        return True,result
    except sa.exc.IntegrityError:
        st.error("This record already exists or another session updated it. Refresh and try again.")
    except (ValueError,sa.exc.SQLAlchemyError) as ex:
        st.error(str(ex) if isinstance(ex,ValueError) else "Database operation failed. Check the database connection.")
    return False,None

def done(msg):
    st.session_state["notice"]=msg
    st.rerun()

if "name" not in st.session_state:
    left, right=st.columns([1.25,1],gap="large")
    with left:
        st.markdown(BRAND,unsafe_allow_html=True)
        hero("Building energy monitor","Hourly demand forecasts and meter investigations")
        st.write("Track electricity use, compare meter readings with expected demand, and follow up on unusual consumption.")
    with right, st.form("login",border=True):
        st.subheader("Sign in")
        name=st.text_input("Username")
        password=st.text_input("Password",type="password")
        if st.form_submit_button("Open workspace",type="primary"):
            with db.connect() as c:
                if login(c,name.strip(),password):
                    st.session_state.name=name.strip()
                    st.rerun()
            st.error("Incorrect credentials or disabled account.")
    st.stop()
with db.connect() as c:
    user=c.execute(sa.select(users).where(users.c.name==st.session_state.name,users.c.enabled==True)).mappings().first()
    if not user:
        st.session_state.clear()
        st.rerun()
    admin=user["role"]=="Admin"
    options=list(c.scalars(sa.select(buildings.c.name).order_by(buildings.c.name))) if admin else [user["building"]]
with st.sidebar:
    st.markdown(BRAND,unsafe_allow_html=True)
    b=st.selectbox("Building / meter",options)
    pages=["Overview","Forecasts","Investigations","Reports"]
    if admin:
        pages+=["Data studio","Model settings","Access control"]
    page=st.radio("Workspace",pages)
    st.divider()
    st.write(f"{user['name']} · {user['role']}")
    if st.button("Sign out"):
        st.session_state.clear()
        st.rerun()
if "notice" in st.session_state:
    st.success(st.session_state.pop("notice"))
with db.connect() as c:
    raw=readings(c,b)
    model=latest(c,b)
    h=history(c,b,model["id"] if model else -1)
    config=c.execute(sa.select(buildings).where(buildings.c.name==b)).mappings().one()
alerts=h[h.signal.isin(["High usage","Low usage"])]
def chart(data):
    base=alt.Chart(data)
    time=alt.X("timestamp:T",title=None)
    band=base.mark_area(color="#9acba7",opacity=.34).encode(x=time,y=alt.Y("low:Q",title="Energy (kWh)"),y2="high:Q")
    lines=base.transform_fold(["actual","estimate"],as_=["series","kWh"]).mark_line(strokeWidth=2.2).encode(x=time,y="kWh:Q",color=alt.Color("series:N",scale=alt.Scale(domain=["actual","estimate"],range=["#126958","#bb6b20"]),legend=alt.Legend(title=None,orient="top")),tooltip=[alt.Tooltip("timestamp:T",format="%b %d, %H:%M"),"series:N",alt.Tooltip("kWh:Q",format=".3f")])
    st.altair_chart((band+lines).properties(height=270).interactive(),use_container_width=True)
def export(df,file):
    st.download_button("Download CSV",df.to_csv(index=False).encode("utf-8-sig"),file,"text/csv")
def view(df,cols):
    st.dataframe(df[cols],hide_index=True,use_container_width=True)
def issue_button():
    if st.button("Generate next-hour forecast",type="primary"):
        ok,target=action(issue,b)
        if ok: done(f"Forecast available for {target:%d %b %Y at %H:%M}.")
if page=="Overview":
    hero("Energy overview",b)
    st.button("Refresh readings",help="Reload meter readings and investigations from the database.")
    if raw.empty:
        st.info("Import hourly readings in Data studio to activate this building.")
        st.stop()
    last=raw.iloc[-1]
    pending=h[h.signal.eq("Awaiting meter")]
    a,z,k=st.columns(3)
    a.metric("Latest meter reading",f"{last.kwh:,.3f} kWh")
    z.metric("Next-hour forecast",f"{pending.iloc[-1].estimate:.3f} kWh" if len(pending) and pending.iloc[-1].timestamp==last.timestamp+pd.Timedelta(hours=1) else "Pending")
    k.metric("Open investigations",int(alerts.status.eq("Open").sum()))
    st.caption(f"Latest meter interval starts {last.timestamp:%d %b %Y, %H:%M} · Hourly energy · Building local time")
    with st.container(border=True):
        st.subheader("Demand profile")
        span=st.radio("Chart period",["24 hours","72 hours","7 days"],index=1,horizontal=True)
        hours={"24 hours":24,"72 hours":72,"7 days":168}.get(span,72)
        if not h.empty:
            chart(h[h.timestamp>h.timestamp.max()-pd.Timedelta(hours=hours)])
            st.caption("Green band shows expected usage. Historical comparisons are chronological backtests. Issued forecasts await a meter reading.")
        else:
            st.line_chart(raw.set_index("timestamp").kwh.tail(hours))
    st.subheader("Recent unusual readings")
    view(alerts.tail(5).iloc[::-1],["timestamp","kind","actual","low","high","signal","status"])
elif page=="Forecasts":
    hero("Forecast desk",b)
    issue_button()
    kind=st.selectbox("Forecast type",["Issued","Backtest"])
    view(h[h.kind.eq(kind)].iloc[::-1],["timestamp","estimate","low","high","actual","signal","run_id","issued"])
elif page=="Investigations":
    hero("Meter investigations",b)
    scope=st.selectbox("Forecast source",["All","Issued","Backtest"])
    status=st.selectbox("Filter status",["Open","Acknowledged","Closed","All"])
    filtered=alerts if scope=="All" else alerts[alerts.kind.eq(scope)]
    filtered=filtered if status=="All" else filtered[filtered.status.eq(status)]
    if filtered.empty:
        st.info("No matching investigations.")
    else:
        filtered=filtered.sort_values("timestamp",ascending=False).set_index("id",drop=False)
        idx=st.selectbox("Select an interval",filtered.index,format_func=lambda i:f"{filtered.loc[i,'timestamp']} · {filtered.loc[i,'signal']} · {filtered.loc[i,'kind']}")
        row=filtered.loc[idx]
        a,z,k=st.columns(3)
        a.metric("Measured",f"{row.actual:.3f} kWh")
        z.metric("Expected range",f"{row.low:.3f} – {row.high:.3f}")
        k.metric("Review status",row.status)
        st.caption("An unusual reading requires inspection. Record the meter, schedule or equipment finding below.")
        with st.form(f"review{idx}"):
            statuses=["Open","Acknowledged","Closed"]
            new=st.selectbox("Update status",statuses,index=statuses.index(row.status))
            note=st.text_area("Inspection finding",value=row.note or "",max_chars=500)
            if st.form_submit_button("Save investigation",type="primary"):
                if new=="Closed" and not note.strip(): st.warning("Add an inspection finding before closing.")
                else:
                    with db.begin() as c:
                        changed=c.execute(pred.update().where(pred.c.id==int(idx),pred.c.building==b,pred.c.status==row.status, pred.c.note.is_(None) if row.note is None else pred.c.note==row.note).values(status=new,note=note.strip(),reviewer=user["name"])).rowcount
                    done("Inspection saved." if changed else "The record changed. Review the latest details.")
elif page=="Reports":
    hero("Energy reports",b)
    if raw.empty:
        st.info("No readings available for export.")
        st.stop()
    minimum,maximum=raw.timestamp.min().date(),max(raw.timestamp.max(),h.timestamp.max() if len(h) else raw.timestamp.max()).date()
    dates=st.date_input("Report dates",(minimum,maximum),min_value=minimum,max_value=maximum)
    if len(dates)==2:
        report=raw.drop(columns="building").merge(h.drop(columns=["building","id"]),on="timestamp",how="outer").sort_values("timestamp")
        report=report[report.timestamp.dt.date.between(*dates)].assign(building=b)
        st.caption(f"{len(report):,} intervals · Energy in kWh · Temperature in °C")
        export(report,"building_energy_report.csv")
        view(report,["timestamp","kwh","estimate","signal","kind","status","note"])
elif admin and page=="Data studio":
    hero("Data studio","Import hourly meter readings and weather observations")
    st.subheader("UCI Appliances Energy Prediction")
    st.write("Metered appliance energy and outdoor temperature from a Belgian residence. Six ten-minute readings form one hourly total. Occupancy is unavailable.")
    a,z=st.columns(2)
    a.link_button("Download original UCI dataset ↗",DOWNLOAD)
    z.link_button("Dataset details and attribution ↗",SOURCE)
    st.download_button("Download bundled hourly CSV",(ROOT/"data"/"uci_hourly.csv").read_bytes(),"uci_hourly.csv","text/csv")
    if b=="UCI residential appliances" and st.button("Fetch and import from UCI"):
        try:
            with st.spinner("Downloading and validating UCI readings…"): d,s=prepare(fetch())
            ok,n=action(ingest,b,d)
            if ok: st.success(f"{n} new hours imported. {len(d)-n} existing hours preserved.")
        except Exception as ex:
            st.error(f"Import failed: {ex}. Use the bundled CSV or upload the original dataset below.")
    st.divider()
    st.subheader("Upload meter data")
    st.caption(f"Destination: {b}. Hourly CSV columns: timestamp, kwh, temp_c (optional), occupancy (optional). Existing intervals are preserved.")
    file=st.file_uploader("Select a CSV or original UCI ZIP",type=["csv","zip"])
    if file:
        try:
            d,stats=prepare(unpack(file.getvalue()))
            st.write(stats)
            st.dataframe(d.head(),hide_index=True)
            if st.button("Import validated hours",type="primary"):
                ok,n=action(ingest,b,d)
                if ok: done(f"Imported {n} new hours. Preserved {len(d)-n} existing intervals.")
        except Exception as ex: st.error(f"Cannot read dataset: {ex}")
    with st.expander("Add a building"):
        with st.form("building"):
            name=st.text_input("Building or meter name",max_chars=80).strip()
            if st.form_submit_button("Create building") and name:
                ok,_=action(lambda c:c.execute(buildings.insert().values(name=name,window_size=48,sigma=2.)))
                if ok: done("Building added. Select it in the sidebar to import data.")
elif admin and page=="Model settings":
    hero("Model settings",b)
    if model:
        a,z,k=st.columns(3)
        a.metric("XGBoost MAE",f"{model['mae']:.3f} kWh")
        z.metric("Previous-day baseline MAE",f"{model['baseline']:.3f} kWh")
        k.metric("Held-out hours",model["test_rows"])
        st.caption(f"Active run {model['id']} · {model['training_rows']} training hours · Training cutoff {model['cutoff']}")
    with st.form("bands"):
        st.subheader("Bollinger Bands")
        w=st.number_input("Prior residuals in rolling window",12,168,int(config["window_size"]))
        m=st.number_input("Standard deviation multiplier",1.,5.,float(config["sigma"]),.25)
        st.caption("Changes apply to future forecasts and new backtests. Saved intervals retain their original limits.")
        if st.form_submit_button("Save limits"):
            ok,_=action(lambda c:c.execute(buildings.update().where(buildings.c.name==b).values(window_size=w,sigma=m)))
            if ok: done("Detection settings saved.")
    st.write("Train on the earliest 80% of eligible readings and evaluate on the remaining 20%. The newly trained model becomes active.")
    if st.button("Train and activate XGBoost",type="primary"):
        with st.spinner("Training and evaluating…"): ok,rid=action(fit,b)
        if ok: done(f"Model run {rid} activated.")
elif admin and page=="Access control":
    hero("Operator access","Manage building assignments and login access")
    with st.form("create"):
        name=st.text_input("New operator username",max_chars=64)
        password=st.text_input("Initial password",type="password")
        assigned=st.selectbox("Assigned building",options)
        if st.form_submit_button("Create operator",type="primary"):
            ok,_=action(account,name,password,"Operator",assigned)
            if ok: done("Operator account created.")
    with db.connect() as c:
        ops=c.execute(sa.select(users).where(users.c.role=="Operator")).mappings().all()
    if ops:
        people={op["name"]:op for op in ops}
        who=st.selectbox("Manage existing operator",list(people))
        op=people[who]
        with st.form("edit"+who):
            dest=st.selectbox("Building access",options,index=options.index(op["building"]))
            enabled=st.checkbox("Account enabled",value=op["enabled"])
            pw=st.text_input("New password (optional)",type="password")
            if st.form_submit_button("Update account"):
                if pw and len(pw)<5: st.warning("Use at least 5 characters.")
                else:
                    vals=dict(building=dest,enabled=enabled)
                    if pw: vals["secret"]=secret(pw)
                    ok,_=action(lambda c:c.execute(users.update().where(users.c.name==who,users.c.role=="Operator").values(**vals)))
                    if ok: done("Account updated.")
