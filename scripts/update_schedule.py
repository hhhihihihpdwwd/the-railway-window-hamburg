"""Download GTFS.DE/DELFI rail schedules and extract Hamburg Hbf calls."""
import csv, datetime as dt, io, json, re, tempfile, urllib.request, zipfile
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo
FEEDS={'fv':'https://download.gtfs.de/germany/fv_free/latest.zip','rv':'https://download.gtfs.de/germany/rv_free/latest.zip'}
TODAY=dt.datetime.now(ZoneInfo('Europe/Berlin')).date()
DATES=[TODAY+dt.timedelta(days=i) for i in range(-1,30)]
def sec(t):
    if not t:return None
    h,m,s=map(int,t.split(':'));return h*3600+m*60+s
def text(s):return re.sub(r'\s+',' ',s or '').strip()
def side(s):
    try:
        # Northwest approach (Dammtor/Altona) vs southeast approach.
        return -1 if float(s['stop_lat'])-53.5528-(float(s['stop_lon'])-10.0068)*.5>0 else 1
    except (ValueError,KeyError,TypeError):return 1
def extract(path,tag):
    with zipfile.ZipFile(path) as z:
        names={n.rsplit('/',1)[-1]:n for n in z.namelist()}
        def rows(n):
            if n not in names:return
            with z.open(names[n]) as f,io.TextIOWrapper(f,encoding='utf-8-sig',newline='') as t:yield from csv.DictReader(t)
        stops={r['stop_id']:r for r in rows('stops.txt')}
        def target(r):
            n=text(r.get('stop_name')).lower()
            if re.search(r'(^|\b)(zob|u-bahn|hauptbahnhof nord|hauptbahnhof süd|hbf/zob|bus)(\b|$)',n):return False
            if re.match(r'^(hamburg[ ,\-]+)?(hbf|hauptbahnhof)(?:$|[\s(,/])',n):
                try:return abs(float(r['stop_lat'])-53.553)<.012 and abs(float(r['stop_lon'])-10.006)<.014
                except (ValueError,KeyError):return True
            return r['stop_id'] in ('8002549','de:02000:8002549')
        targets={i for i,r in stops.items() if target(r)}
        for _ in range(3):targets|={i for i,r in stops.items() if r.get('parent_station') in targets}
        if not targets:raise ValueError('Hamburg Hbf missing from '+tag)
        print(tag,'station stops',len(targets),[stops[i]['stop_name'] for i in list(targets)[:12]])
        routes={r['route_id']:r for r in rows('routes.txt')}
        agencies={r['agency_id']:r.get('agency_name','') for r in rows('agency.txt')}
        trips={r['trip_id']:r for r in rows('trips.txt')}
        calendar={r['service_id']:r for r in rows('calendar.txt')}
        exceptions=defaultdict(dict)
        for r in rows('calendar_dates.txt'):exceptions[r['service_id']][r['date']]=int(r['exception_type'])
        def services(s):
            c=calendar.get(s);x=exceptions[s];out=[]
            for d in DATES:
                k=d.strftime('%Y%m%d')
                if k in x:active=x[k]==1
                else:active=bool(c and c['start_date']<=k<=c['end_date'] and c[d.strftime('%A').lower()]=='1')
                if active:out.append(d.isoformat())
            return out
        hits={r['trip_id'] for r in rows('stop_times.txt') if r['stop_id'] in targets and r['trip_id'] in trips}
        calls=defaultdict(list)
        for r in rows('stop_times.txt'):
            if r['trip_id'] in hits:calls[r['trip_id']].append(r)
        output=[]
        for tid,seq in calls.items():
            t=trips[tid];route=routes.get(t['route_id'],{});agency=agencies.get(route.get('agency_id'),'')
            rt=route.get('route_type','')
            if rt and rt not in ('2','100','101','102','103','104','105','106','107','108','109','110','111','112','113','114','115','116','117'):continue
            line=text(t.get('trip_short_name') or route.get('route_short_name') or route.get('route_long_name') or 'Zug')
            desc=' '.join((line,text(route.get('route_short_name')),text(route.get('route_long_name')),agency))
            if re.search(r'\bICE\b',desc,re.I):k='ICE'
            elif re.search(r'\b(IC|Intercity)\b',desc,re.I):k='IC'
            elif re.search(r'\b(EC|ECE|Eurocity)\b',desc,re.I):k='EC'
            elif re.search(r'\b(NJ|EN|Nightjet)\b',desc,re.I):k='NJ'
            elif re.search(r'Flixtrain|\bFLX\b',desc,re.I):k='FLX'
            elif re.search(r'S-Bahn|\bS\s*[1-9]\b',desc,re.I):k='S'
            elif re.search(r'metronom|\bME\b',desc,re.I):k='ME'
            elif re.search(r'\bRE\s*\d',desc,re.I):k='RE'
            else:k='IC' if tag=='fv' else 'RB'
            short=text(route.get('route_short_name'))
            if not re.search(r'[A-Za-z]',line) and short:line=short+' '+line
            if not line:line=k
            days=services(t['service_id'])
            if not days:continue
            seq.sort(key=lambda r:int(r['stop_sequence']))
            for i,c in enumerate(seq):
                if c['stop_id'] not in targets:continue
                try:a=sec(c.get('arrival_time'));d=sec(c.get('departure_time'))
                except ValueError:continue
                if a is None and d is None:continue
                if a is None:a=d
                if d is None:d=a
                if d<a:d=a
                # GTFS terminal calls frequently have equal arr/dep; only animations
                # approximate door dwell, the displayed published times remain intact.
                st=stops[c['stop_id']]
                platform=text(st.get('platform_code'))
                if not platform:
                    m=re.search(r'(?:Gleis|Gl\.?)\s*(\d{1,2})',st.get('stop_name',''),re.I)
                    platform=m.group(1) if m else ''
                m=re.match(r'^(\d{1,2})(?:\D|$)',platform)
                p=int(m.group(1)) if m else 0
                prev=next((stops.get(q['stop_id'],{}) for q in reversed(seq[:i]) if q['stop_id'] not in targets),{})
                nxt=next((stops.get(q['stop_id'],{}) for q in seq[i+1:] if q['stop_id'] not in targets),{})
                origin=stops.get(seq[0]['stop_id'],{}).get('stop_name','–')
                destination=text(t.get('trip_headsign')) or stops.get(seq[-1]['stop_id'],{}).get('stop_name','–')
                incoming=side(prev) if prev else -side(nxt)
                outgoing=side(nxt) if nxt else -incoming
                output.append((dict(id=tag+':'+tid+':'+str(i),a=a,d=d,k=k,line=line,to=destination,**{'from':origin},p=p,dir=incoming,out=outgoing),days))
        if not output:raise ValueError('No valid calls in '+tag)
        print(tag,len(output),'calls')
        return output
def main():
    allrows=[]
    with tempfile.TemporaryDirectory() as tmp:
        for tag,url in FEEDS.items():
            path=Path(tmp)/(tag+'.zip')
            req=urllib.request.Request(url,headers={'User-Agent':'RailwayWindowHamburg/1.0'})
            with urllib.request.urlopen(req,timeout=180) as r,path.open('wb') as f:
                while chunk:=r.read(1024*1024):f.write(chunk)
            allrows.extend(extract(path,tag))
    trains=[];days=defaultdict(list);seen={}
    for e,ds in allrows:
        key=(e['line'],e['a'],e['d'],e['to'],e['from'])
        if key not in seen:seen[key]=len(trains);trains.append(e)
        idx=seen[key]
        for d in ds:days[d].append(idx)
    if TODAY.isoformat() not in days:raise ValueError('No calls for today')
    data={'generated':TODAY.isoformat(),'source':'GTFS.DE / DELFI, CC BY 4.0','trains':trains,'days':{d:sorted(set(v)) for d,v in days.items()}}
    Path('schedule.json').write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    print(len(trains),'unique calls;',len(days),'service days;',len(days[TODAY.isoformat()]),'today')
if __name__=='__main__':main()
