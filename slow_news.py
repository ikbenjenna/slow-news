import argparse, calendar, datetime as dt, html, json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from difflib import SequenceMatcher
from html.parser import HTMLParser
import hashlib

ROOT = Path(__file__).resolve().parent
KST = dt.timezone(dt.timedelta(hours=9))
CATEGORIES = ['경제·금융', 'AI·테크', '프로덕트·비즈니스', 'Japan Today']
class Plain(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]
    def handle_data(self, data): self.parts.append(data)
def clean(value):
    p=Plain(); p.feed(str(value or '')); return ' '.join(' '.join(p.parts).split())
def target_day(now): return now.astimezone(KST).date()-dt.timedelta(days=1)
def safe_url(url):
    try:
        p=urlsplit(url); return p.scheme in ('http','https') and bool(p.hostname) and not p.username and not p.password
    except ValueError: return False

def fetch_feed(feed, day):
    import feedparser
    name, category, url=feed
    try:
        req=Request(url,headers={'User-Agent':'SlowNewsReader/1.0 (personal RSS reader)'})
        with urlopen(req,timeout=20) as response:
            raw=response.read(4_000_001)
        if len(raw)>4_000_000: raise ValueError('feed too large')
        parsed=feedparser.parse(raw)
        if not parsed.version or (not parsed.entries and parsed.bozo): raise ValueError('invalid feed')
        rows=[]
        for entry in parsed.entries[:250]:
            stamp=entry.get('published_parsed') or entry.get('created_parsed')
            if not stamp: continue
            published=dt.datetime.fromtimestamp(calendar.timegm(stamp),dt.timezone.utc).astimezone(KST)
            if published.date()!=day: continue
            title=clean(entry.get('title')); summary=clean(entry.get('summary')); link=entry.get('link','')
            content=' '.join(clean(v.get('value')) for v in entry.get('content',[]) if isinstance(v,dict))
            if len(content)>len(summary): summary=content
            if 'news.google.com' in urlsplit(url).hostname: continue  # Search headlines alone are not enough evidence
            if normalize(summary)==normalize(title): continue
            if not title or len(summary)<65 or not safe_url(link): continue
            source=clean(entry.get('source',{}).get('title')) or name
            rows.append(dict(id=hashlib.sha256(link.encode()).hexdigest()[:16],category=category,source=source,url=link,published_at=published.isoformat(),title=title[:250],description=summary[:1400]))
        print(f'{name}: RSS parsed ({len(parsed.entries)} entries), {len(rows)} eligible candidates',flush=True)
        return rows,True
    except Exception as exc:
        print(f'{name}: unavailable ({type(exc).__name__})',file=sys.stderr); return [],False

def normalize(s): return re.sub(r'[^\w]+','',s.casefold())
def shortlist(rows, limit):
    unique=[]; ids=set(); titles=[]
    for r in sorted(rows,key=lambda x:x['published_at'],reverse=True):
        t=normalize(r['title'])
        if r['id'] in ids or any(SequenceMatcher(None,t,s).ratio()>=.88 for s in titles): continue
        ids.add(r['id']); titles.append(t); unique.append(r)
    # Round-robin across publishers as well as categories; one busy feed cannot monopolize candidates.
    buckets={}
    for c in CATEGORIES:
        sources={}
        for r in unique:
            if r['category']==c: sources.setdefault(r['source'],[]).append(r)
        buckets[c]=[]
        while any(sources.values()):
            for items in sources.values():
                if items: buckets[c].append(items.pop(0))
    result=[]
    while len(result)<limit and any(buckets.values()):
        for c in CATEGORIES:
            if buckets[c] and len(result)<limit: result.append(buckets[c].pop(0))
    return result

def edit(rows, model):
    key=os.environ.get('GEMINI_API_KEY');
    if not key: raise RuntimeError('Missing GEMINI_API_KEY')
    if not re.fullmatch(r'[a-zA-Z0-9._-]+',model): raise ValueError('invalid model')
    prompt=(ROOT/'prompts/editor.txt').read_text(encoding='utf-8')
    schema={'type':'ARRAY','items':{'type':'OBJECT','properties':{k:{'type':'STRING'} for k in ('id','category','title','summary')},'required':['id','category','title','summary']}}
    body={'systemInstruction':{'parts':[{'text':prompt}]},'contents':[{'parts':[{'text':json.dumps([{k:v for k,v in r.items() if k!='url'} for r in rows],ensure_ascii=False)}]}],'generationConfig':{'responseMimeType':'application/json','responseSchema':schema,'maxOutputTokens':4096,'temperature':0.2}}
    req=Request('https://generativelanguage.googleapis.com/v1beta/models/'+model+':generateContent',data=json.dumps(body,ensure_ascii=False).encode(),headers={'Content-Type':'application/json','x-goog-api-key':key},method='POST')
    for attempt in range(3):
        try:
            with urlopen(req,timeout=120) as response: result=json.load(response)
            break
        except HTTPError as exc:
            if exc.code not in (429,500,502,503,504) or attempt==2: raise RuntimeError(f'Gemini HTTP {exc.code}') from None
            delay = 30 * (2 ** attempt)
            print(f'Gemini HTTP {exc.code}; retry in {delay}s', flush=True)
            time.sleep(delay)
        except (URLError, TimeoutError) as exc:
            if attempt==2: raise RuntimeError('Gemini network unavailable') from None
            time.sleep(30 * (2 ** attempt))
    print('Gemini usage:',json.dumps(result.get('usageMetadata',{})))
    text=''.join(p.get('text','') for p in result['candidates'][0]['content']['parts'] if not p.get('thought'))
    return json.loads(text)

def validate(output, rows):
    if not isinstance(output,list) or not 1<=len(output)<=6: raise ValueError('expected 1–6 stories')
    by_id={r['id']:r for r in rows}; used=set(); result=[]
    for item in output:
        if not isinstance(item,dict): raise ValueError('invalid item')
        id=item.get('id'); cat=item.get('category'); title=item.get('title'); summary=item.get('summary')
        if not isinstance(id,str) or id not in by_id or id in used or cat not in CATEGORIES: raise ValueError('invalid source or category')
        if not isinstance(title,str) or not isinstance(summary,str): raise ValueError('invalid article text type')
        title=' '.join(title.split()); summary=' '.join(summary.split())
        if not 1<=len(title)<=42 or not 45<=len(summary)<=180:
            print(f'Skipping article {id}: title={len(title)}, summary={len(summary)}', flush=True)
            continue
        if len(summary)>140:
            # Prefer complete sentences; never truncate in the middle of a fact.
            ends=[m.end() for m in re.finditer(r'[.!?。！？](?=\s|$)',summary) if 60<=m.end()<=140]
            if ends: summary=summary[:ends[-1]]
        if not re.search('[가-힣]',title+summary) or any(ch in title+summary for ch in '\r\n<>'): raise ValueError('invalid article text')
        used.add(id); r=by_id[id]
        if (cat=='Japan Today') != (r['category']=='Japan Today'): raise ValueError('invalid Japan source')
        if cat=='Japan Today' and any(a['category']==cat for a in result): raise ValueError('maximum one Japan story')
        result.append(dict(category=cat,title=title,summary=summary,source=r['source'],url=r['url'],published_at=r['published_at']))
    if not result: raise ValueError('No valid articles; previous deployment remains unchanged')
    # Conservative estimate for the 698px-wide 21px Korean body text area.
    import math
    import unicodedata
    def lines(text, width):
        units=sum(1 if unicodedata.east_asian_width(ch) in ('F','W','A') else .65 for ch in text)
        return max(1,math.ceil(units/width))
    def height(a): return max(126,46+30*lines(a['title'],28)+28*lines(a['summary'],31))
    while len(result)>1 and sum(map(height,result))>860:
        counts={c:sum(a['category']==c for a in result) for c in CATEGORIES}
        choices=[i for i,a in enumerate(result) if a['category']!='Japan Today' and counts[a['category']]>1] or [i for i,a in enumerate(result) if a['category']!='Japan Today']
        if not choices: break
        result.pop(choices[-1])
    if sum(map(height,result))>860: raise ValueError('Edition exceeds estimated screen budget')
    return sorted(result,key=lambda x:CATEGORIES.index(x['category']))

def render(edition, out):
    out.mkdir(parents=True,exist_ok=True)
    template=(ROOT/'template.html').read_text(encoding='utf-8')
    esc=lambda s:html.escape(str(s),quote=True)
    articles=[]
    for r in edition['articles']:
        articles.append('<article><div class="article-meta"><div class="category">'+esc(r['category'])+'</div><div class="source"><a href="'+esc(r['url'])+'">'+esc(r['source'])+' · '+esc(r['published_at'][5:10])+'</a></div></div><h2>'+esc(r['title'])+'</h2><p>'+esc(r['summary'])+'</p></article>')
    page=template.replace('<!--ARTICLES-->',''.join(articles)).replace('EDITION_DATE',esc(edition['edition_date'])).replace('NEWS_DATE',esc(edition['news_date']))
    (out/'latest.json').write_text(json.dumps(edition,ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'index.html').write_text(page,encoding='utf-8')
    (out/'.nojekyll').touch()

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--date',help='news date in KST'); parser.add_argument('--collect-only',action='store_true'); parser.add_argument('--output',default='public'); args=parser.parse_args()
    config=json.loads((ROOT/'config.json').read_text()); day=dt.date.fromisoformat(args.date) if args.date else target_day(dt.datetime.now(KST))
    with ThreadPoolExecutor(max_workers=6) as pool: batches=list(pool.map(lambda f:fetch_feed(f,day),config['feeds']))
    rows=shortlist([r for batch,ok in batches for r in batch],config['max_candidates']); print(f'Feeds successful: {sum(ok for _,ok in batches)}/{len(batches)}; shortlist: {len(rows)}')
    if args.collect_only: return
    if not rows: raise RuntimeError('No eligible news; previous deployment remains unchanged')
    model=os.environ.get('GEMINI_MODEL') or config['model']
    models=list(dict.fromkeys([model]+config.get('fallback_models',[])))
    for i, candidate in enumerate(models):
        try:
            articles=validate(edit(rows,candidate),rows)
            break
        except RuntimeError as exc:
            if str(exc) not in ('Gemini HTTP 429','Gemini HTTP 500','Gemini HTTP 502','Gemini HTTP 503','Gemini HTTP 504','Gemini network unavailable') or i==len(models)-1: raise
            print('Primary model unavailable; trying configured fallback',flush=True)
    edition=dict(schema_version=1,edition_date=(day+dt.timedelta(days=1)).isoformat(),news_date=day.isoformat(),generated_at=dt.datetime.now(KST).isoformat(),articles=articles)
    render(edition,Path(args.output))
if __name__=='__main__': main()
