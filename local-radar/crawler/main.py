"""Conservative event collector: RSS items with embedded JSON-LD Event metadata only."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
import feedparser
import requests
from bs4 import BeautifulSoup

ROOT=Path(__file__).resolve().parents[1]
ZONE=ZoneInfo('America/Los_Angeles')
WORDS={'Car shows & automotive':['car show','automotive','motorsport','cars and coffee'],'Outdoor activities & hiking':['hike','hiking','trail','outdoor'],'Fishing & outdoor expos':['fishing','angling','outdoor expo'],'Festivals & seasonal events':['festival','fair','holiday','parade'],'Farmers & vintage markets':['farmers market','flea market','vintage'],'Sports':['sports','football','baseball','basketball','soccer'],'Pool & billiards':['billiards','pool tournament','nine ball'],'Gaming & technology':['gaming','esports','technology'],'Antiques & swap meets':['antique','swap meet'],'Community events':['community','neighborhood'],'Comedy':['comedy','stand-up','improv'],'Live music':['concert','live music','live band']}

def graph(obj):
    if isinstance(obj,list):
        for child in obj:yield from graph(child)
    elif isinstance(obj,dict):
        types=obj.get('@type',[])
        if isinstance(types,str):types=[types]
        if 'Event' in types:yield obj
        for key in ('@graph','mainEntity','itemListElement'):
            if key in obj:yield from graph(obj[key])

def event(obj,link,source,now):
    title=obj.get('name','')
    raw=obj.get('startDate','')
    if not isinstance(title,str) or not isinstance(raw,str) or not title.strip():return None
    try:
        d=datetime.fromisoformat(raw.replace('Z','+00:00'))
        if d.tzinfo is None:d=d.replace(tzinfo=ZONE)
    except ValueError:return None
    local=d.astimezone(ZONE)
    if not now.date()<=local.date()<=now.date()+timedelta(days=30):return None
    loc=obj.get('location') or {}
    if isinstance(loc,list):loc=loc[0] if loc else {}
    if not isinstance(loc,dict):loc={'name':str(loc)}
    address=loc.get('address') or {}
    if not isinstance(address,dict):address={}
    city=address.get('addressLocality','') or ''
    venue=loc.get('name','') or ''
    description=obj.get('description','')
    blob=(title+' '+description).lower() if isinstance(description,str) else title.lower()
    scores={c:sum(x in blob for x in kws) for c,kws in WORDS.items()}
    category=max(scores,key=scores.get) if any(scores.values()) else 'Community events'
    event_url=obj.get('url') or link
    if not isinstance(event_url,str) or urlparse(event_url).scheme not in ('https','http'):event_url=link
    key=hashlib.sha256((title.lower()+'|'+local.date().isoformat()+'|'+str(city).lower()).encode()).hexdigest()[:20]
    return {'id':key,'title':title[:180],'start':d.isoformat(),'city':str(city)[:120],'venue':str(venue)[:120],'category':category,'url':event_url,'source':source}

def main():
    feeds=json.loads((ROOT/'config/sources.json').read_text()).get('feeds',[])
    now=datetime.now(ZONE)
    output={};errors=[]
    for src in feeds:
        name=src.get('name','Unnamed');url=src.get('url','')
        if urlparse(url).scheme!='https':errors.append(name+': HTTPS required');continue
        try:
            resp=requests.get(url,timeout=15,allow_redirects=False,headers={'User-Agent':'LocalRadar/0.1 (+https://github.com/Charlies54/local-radar)'})
            resp.raise_for_status()
            if len(resp.content)>2_000_000:raise ValueError('Feed too large')
            parsed=feedparser.parse(resp.content)
            for item in parsed.entries[:100]:
                link=item.get('link','')
                if urlparse(link).scheme not in ('https','http'):continue
                for raw in [item.get('summary','')]+[c.get('value','') for c in item.get('content',[])]:
                    soup=BeautifulSoup(raw,'html.parser')
                    for script in soup.find_all('script',type='application/ld+json'):
                        try: data=json.loads(script.string or script.get_text())
                        except (ValueError,TypeError):continue
                        for ob in graph(data):
                            ev=event(ob,link,name,now)
                            if ev:output[ev['id']]=ev
        except Exception as exc:
            errors.append(name+': '+str(exc)[:140])
    data=sorted(output.values(),key=lambda e:e['start'])
    (ROOT/'public/events.json').write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n')
    status={'updated_at':datetime.now(timezone.utc).isoformat(),'source_count':len(feeds),'events_count':len(data),'errors':errors}
    (ROOT/'public/status.json').write_text(json.dumps(status,indent=2)+'\n')
    print(json.dumps(status))

if __name__=='__main__':main()
