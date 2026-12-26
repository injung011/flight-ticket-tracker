import os,json,csv,sqlite3,urllib.request,urllib.parse,datetime,smtplib
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo
c=json.loads(Path("config.json").read_text())
today=datetime.datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
if today>=c["outbound_date"]: raise SystemExit("Tracking period ended")
key=os.environ["SERPAPI_API_KEY"].strip()
if not key: raise RuntimeError("SERPAPI_API_KEY is empty")
def search(**kw):
    p=dict(engine="google_flights",api_key=key,currency="KRW",hl="en",gl="kr",adults=1,travel_class=1,type=1,departure_id=c["origin"],arrival_id=c["destination"],outbound_date=c["outbound_date"])
    p.update(kw)
    with urllib.request.urlopen("https://serpapi.com/search.json?"+urllib.parse.urlencode(p),timeout=90) as r: d=json.load(r)
    if d.get("error") and "hasn't returned any results" in str(d["error"]):
        print("No results for this query; trying next candidate")
        return []
    if d.get("error"):
        detail=str(d["error"]).replace(key,"[REDACTED]") if key else "Missing API key"
        raise RuntimeError("Flight provider: "+detail)
    return d.get("best_flights",[])+d.get("other_flights",[])
def valid(x):
    return bool(x.get("flights")) and all(str(f.get("flight_number","")).startswith(("AM ","AM0","AM1","AM2","AM3","AM4","AM5","AM6","AM7","AM8","AM9")) for f in x["flights"])
offers=[]
for day in c["return_departure_candidates"]:
    for out in sorted(search(return_date=day),key=lambda x:(len(x.get("flights",[])),x.get("price",10**12))):
        if not valid(out) or not out.get("departure_token"): continue
        # Limit to one outbound selection per candidate date to stay within quota.
        for back in search(return_date=day,departure_token=out["departure_token"]):
            if not valid(back): continue
            end=back["flights"][-1]["arrival_airport"]
            if end.get("id")!="ICN" or not end.get("time","").startswith(c["arrival_date"]): continue
            price=back.get("price")
            if isinstance(price,(int,float)) and price>0:
                offers.append((len(out["flights"])-1,len(back["flights"])-1,price,day))
        break
# Google Flights quoted fare is per traveler; multiplied total is indicative.
best=min(offers,key=lambda x:(x[0],x[1],x[2])) if offers else None
Path("docs").mkdir(exist_ok=True)
db=sqlite3.connect("docs/prices.sqlite")
db.execute("CREATE TABLE IF NOT EXISTS prices(day TEXT PRIMARY KEY, price INTEGER, outbound_stops INTEGER, inbound_stops INTEGER, return_date TEXT)")
db.execute("INSERT OR REPLACE INTO prices VALUES(?,?,?,?,?)",(today,best[2],best[0],best[1],best[3]) if best else (today,None,None,None,None))
db.commit()
rows=db.execute("SELECT * FROM prices ORDER BY day").fetchall()
with open("docs/prices.csv","w",newline="") as f:
    w=csv.writer(f);w.writerow(["date","price_per_person_krw","outbound_connections","inbound_connections","return_date"]);w.writerows(rows)
validrows=[r for r in rows if r[1] is not None]
body=f"{today} | ICN-MEX | Aeromexico | 8 adults\n"
if best:
    body+=f"Indicative fare per person: KRW {best[2]:,}\nEstimated total (8 seats not verified): KRW {best[2]*8:,}\nLowest recorded: KRW {min(r[1] for r in validrows):,}\n"
    prev=[r for r in validrows if r[0]<today]
    if prev: body+=f"Change vs last available quote: KRW {best[2]-prev[-1][1]:+,}\n"
else: body+="No matching quote found. This is not a zero fare.\n"
body+="https://github.com/injung011/flight-ticket-tracker/blob/main/docs/prices.csv"
Path("docs/report.txt").write_text(body)
if validrows:
    lo=min(r[1] for r in validrows);hi=max(r[1] for r in validrows)
    pts=" ".join(f"{40+i*720/max(1,len(rows)-1):.1f},{240-(r[1]-lo)*190/max(1,hi-lo):.1f}" for i,r in enumerate(rows) if r[1] is not None)
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 280"><rect width="800" height="280" fill="white"/><text x="40" y="25">KRW {lo:,} - {hi:,} | {rows[0][0]} to {rows[-1][0]}</text><polyline points="{pts}" fill="none" stroke="#2563eb" stroke-width="3"/></svg>'
    Path("docs/chart.svg").write_text(svg)
if all(os.getenv(k) for k in ("MAIL_USER","MAIL_PASSWORD","MAIL_TO")):
    m=EmailMessage();m["Subject"]="Mexico mission flight price | "+today;m["From"]=os.environ["MAIL_USER"];m["To"]=os.environ["MAIL_TO"];m.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com",465,timeout=30) as s:
        s.login(os.environ["MAIL_USER"],os.environ["MAIL_PASSWORD"]);s.send_message(m)
