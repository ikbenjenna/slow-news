import argparse, calendar, datetime as dt, html, json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler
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
        stats={"missing_date":0,"other_date":0,"search_only":0,"short":0}
        for entry in parsed.entries:
            stamp=entry.get('published_parsed') or entry.get('created_parsed')
            if not stamp: stats["missing_date"]+=1; continue
            published=dt.datetime.fromtimestamp(calendar.timegm(stamp),dt.timezone.utc).astimezone(KST)
            if published.date()!=day: stats["other_date"]+=1; continue
            title=clean(entry.get('title')); summary=clean(entry.get('summary')); link=entry.get('link','')
            content=' '.join(clean(v.get('value')) for v in entry.get('content',[]) if isinstance(v,dict))
            if len(content)>len(summary): summary=content
            if 'news.google.com' in urlsplit(url).hostname: stats['search_only']+=1; continue  # Search headlines alone are not enough evidence
            if normalize(summary)==normalize(title): summary=""
            if not title or not safe_url(link): continue
            if len(summary)<65: stats["short"]+=1
            source=clean(entry.get('source',{}).get('title')) or name
            rows.append(dict(id=hashlib.sha256(link.encode()).hexdigest()[:16],category=category,source=source,url=link,published_at=published.isoformat(),title=title[:250],description=summary[:2500]))
        print(f'{name}: RSS parsed ({len(parsed.entries)} entries), {len(rows)} eligible candidates; diagnostics={stats}',flush=True)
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

def ask(payload, model, stage, schema):
    key=os.environ.get('GEMINI_API_KEY')
    if not key: raise RuntimeError('Missing GEMINI_API_KEY')
    if not re.fullmatch(r'[a-zA-Z0-9._-]+',model): raise ValueError('invalid model')
    prompt=(ROOT/'prompts'/f'{stage}.txt').read_text(encoding='utf-8')
    body={'systemInstruction':{'parts':[{'text':prompt}]},'contents':[{'parts':[{'text':json.dumps(payload,ensure_ascii=False)}]}],'generationConfig':{'responseMimeType':'application/json','responseSchema':schema,'maxOutputTokens':8192,'temperature':0.1}}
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
    print(f'Gemini {stage} usage:',json.dumps(result.get('usageMetadata',{})))
    text=''.join(p.get('text','') for p in result['candidates'][0]['content']['parts'] if not p.get('thought'))
    return json.loads(text)

QUOTAS={'경제·금융':2,'AI·테크':2,'프로덕트·비즈니스':2,'Japan Today':1}
AI_RE=re.compile(r'(?i)\b(?:AI|LLM|chatgpt|gemini|claude|anthropic|openai)\b|인공지능|생성형|앤트로픽|오픈AI|챗GPT|클로드|AIモデル|生成AI')
EXCLUDED=re.compile(r'(?i)\b(?:earthquake|shooting|airstrike|murder|wildfire|hostage)\b|지진|총격|공습|살인|산불|인질|전쟁|재난')
ENTITY_ALIASES={'anthropic':r'anthropic|앤트로픽|アンソロピック','openai':r'openai|오픈ai|オープンai','google':r'google|구글|グーグル','microsoft':r'microsoft|마이크로소프트|マイクロソフト','apple':r'\bapple\b|애플|アップル','meta':r'\bmeta\b|메타|メタ','nvidia':r'nvidia|엔비디아|エヌビディア','amazon':r'amazon|아마존|アマゾン','spotify':r'spotify|스포티파이|スポティファイ'}
def known_entity(text):
    for key,pat in ENTITY_ALIASES.items():
        if re.search(pat,text,re.I): return key
    return ''
def schema(fields, booleans=(), ints=()):
    return {'type':'ARRAY','items':{'type':'OBJECT','properties':{k:{'type':'BOOLEAN' if k in booleans else 'INTEGER' if k in ints else 'STRING'} for k in fields},'required':list(fields)}}
CLASS_SCHEMA=schema(('id','category','entity','event','ai','japan_local','score'),('ai','japan_local'),('score',))
WRITE_SCHEMA=schema(('id','title','summary'))

def classify(output, rows):
    if not isinstance(output,list): raise ValueError('invalid classification')
    by_id={r['id']:r for r in rows}; seen=set(); result=[]
    for a in output:
        if not isinstance(a,dict): continue
        i=a.get('id'); c=a.get('category'); r=by_id.get(i) if isinstance(i,str) else None
        if not r or i in seen or c not in QUOTAS: continue
        if (c=='Japan Today') != (r['category']=='Japan Today'): continue
        if c=='Japan Today' and a.get('japan_local') is not True: continue
        if type(a.get('ai')) is not bool or type(a.get('score')) is not int or not 0<=a['score']<=100: continue
        if not isinstance(a.get('entity'),str) or not isinstance(a.get('event'),str): continue
        ai=a['ai'] or bool(AI_RE.search(r['title']))
        if ai and c!='AI·테크': continue
        if EXCLUDED.search(r['title']): continue
        entity=known_entity(r['title']) or normalize(a['entity'])
        event=normalize(a['event'])
        if not entity or not event or a['score']<55: continue
        seen.add(i); result.append(dict(r,category=c,entity=entity,event=event,ai=ai,score=a['score']))
    return result

def reserve(rows):
    # Up to 3 candidates per category, alternating categories; final limits applied after writing.
    result=[]; buckets={c:sorted([r for r in rows if r['category']==c],key=lambda r:r['score'],reverse=True) for c in CATEGORIES}
    for c in CATEGORIES:
        seen=set(); diverse=[]
        for r in buckets[c]:
            if r["entity"] in seen: continue
            seen.add(r["entity"]); diverse.append(r)
        buckets[c]=diverse
    for n in range(3):
        for c in CATEGORIES:
            if len(buckets[c])>n: result.append(buckets[c][n])
    return result

ALLOWED_HOSTS=('hankyung.com','yna.co.kr','bok.or.kr','reuters.com','cnbc.com','ft.com','theverge.com','techcrunch.com','arstechnica.com','openai.com','blog.google','microsoft.com','about.fb.com','apple.com','lennysnewsletter.com','stratechery.com','producttalk.org','hada.io','nhk.or.jp','nikkei.com','itmedia.co.jp','watch.impress.co.jp','toyokeizai.net','yahoo.co.jp')
def allowed_article(url):
    if not safe_url(url): return False
    p=urlsplit(url); h=p.hostname.lower()
    try: return p.scheme=='https' and p.port in (None,443) and any(h==d or h.endswith('.'+d) for d in ALLOWED_HOSTS)
    except ValueError: return False
class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not allowed_article(newurl): raise ValueError('article redirect blocked')
        return super().redirect_request(req,fp,code,msg,headers,newurl)
class Paragraphs(HTMLParser):
    def __init__(self): super().__init__(); self.depth=0; self.in_p=False; self.parts=[]; self.paragraphs=[]
    def handle_starttag(self,tag,attrs):
        if tag=='article': self.depth+=1
        if tag=='p' and self.depth: self.in_p=True; self.parts=[]
    def handle_endtag(self,tag):
        if tag=='p' and self.in_p:
            text=' '.join(' '.join(self.parts).split()); self.in_p=False
            if len(text)>=45: self.paragraphs.append(text)
        if tag=='article' and self.depth: self.depth-=1
    def handle_data(self,data):
        if self.in_p: self.parts.append(data)
def enrich(r):
    if not allowed_article(r['url']): return r
    try:
        req=Request(r['url'],headers={'User-Agent':'SlowNewsReader/1.0 (personal RSS reader)'})
        with build_opener(SafeRedirect()).open(req,timeout=10) as response:
            if not allowed_article(response.geturl()): return r
            if 'html' not in response.headers.get('Content-Type','').lower(): return r
            data=response.read(1_000_001)
            if len(data)>1_000_000: return r
            charset=response.headers.get_content_charset() or 'utf-8'
        parser=Paragraphs(); parser.feed(data.decode(charset,errors='replace'))
        body=' '.join(dict.fromkeys(parser.paragraphs))[:4000]
        if len(body)>len(r['description']): return dict(r,description=body)
    except Exception: pass
    return r

def read_history(day, base):
    if not base: return []
    result=[]
    for file in ('history.json','latest.json'):
        try:
            with urlopen(base.rstrip('/')+'/'+file,timeout=10) as response:
                data=json.loads(response.read(300_000))
            entries=data if isinstance(data,list) else [data]
            for e in entries:
                if not isinstance(e,dict) or not isinstance(e.get('news_date'),str) or not isinstance(e.get('articles'),list): continue
                d=dt.date.fromisoformat(e['news_date'])
                if day-dt.timedelta(days=7)<=d<day and not any(x['news_date']==e['news_date'] for x in result): result.append(e)
        except Exception as exc: print(f'History {file}: {type(exc).__name__}; continuing',flush=True)
    return result

def history_evidence(history):
    return [{ 'news_date':e['news_date'], 'articles':[{k:a.get(k,'') for k in ('category','title','summary','event','entity')} for a in e['articles'] if isinstance(a,dict)]} for e in history]

def lines(text,width):
    import math,unicodedata
    units=sum(1 if unicodedata.east_asian_width(ch) in ('F','W','A') else .65 for ch in text)
    return max(1,math.ceil(units/width))
def height(a): return max(126,46+30*lines(a['title'],28)+28*lines(a['summary'],31))

def validate(output, rows, history=()):
    if not isinstance(output,list): raise ValueError('invalid writer output')
    by_id={r['id']:r for r in rows}; candidates=[]; used=set()
    for a in output:
        if not isinstance(a,dict): continue
        i=a.get('id'); r=by_id.get(i) if isinstance(i,str) else None
        if not r or i in used: continue
        title=a.get('title'); summary=a.get('summary')
        if not isinstance(title,str) or not isinstance(summary,str): continue
        title=' '.join(title.split()); summary=' '.join(summary.split())
        if not 1<=len(title)<=42 or not 60<=len(summary)<=165 or not re.search('[가-힣]',title+summary) or any(ch in title+summary for ch in '<>'): continue
        if EXCLUDED.search(title): continue
        ai=r['ai'] or bool(AI_RE.search(title))
        if ai and r['category']!='AI·테크': continue
        if len(r['description'])<65: continue
        previous=[old for edition in history for old in edition['articles'] if isinstance(old,dict)]
        if any(old.get('url')==r['url'] or SequenceMatcher(None,normalize(title),normalize(str(old.get('title','')))).ratio()>=.92 for old in previous): continue
        used.add(i)
        candidates.append(dict(category=r['category'],title=title,summary=summary,source=r['source'],url=r['url'],published_at=r['published_at'],entity=r['entity'],event=r['event'],ai=ai,score=r['score']))
    # Round 1 prioritises category coverage; round 2 adds breadth, respecting whole-edition deduplication.
    chosen=[]; counts={c:0 for c in CATEGORIES}; entities=set(); events=set()
    buckets={c:sorted([a for a in candidates if a['category']==c],key=lambda a:a['score'],reverse=True) for c in CATEGORIES}
    for n in range(2):
        for c in CATEGORIES:
            if n>=QUOTAS[c]: continue
            for a in buckets[c]:
                if a['entity'] in entities or a['event'] in events or any(SequenceMatcher(None,a['event'],event).ratio()>=.87 for event in events): continue
                if a['ai'] and sum(x['ai'] for x in chosen)>=2: continue
                if sum(map(height,chosen))+height(a)>860: continue
                chosen.append(a); counts[c]+=1; entities.add(a['entity']); events.add(a['event']); break
    print('Final categories:',counts,flush=True)
    if len(chosen)<3 or sum(v>0 for v in counts.values())<3: raise ValueError('Edition diversity below minimum (3 stories / 3 categories); previous publication preserved')
    return sorted(chosen,key=lambda a:CATEGORIES.index(a['category']))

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
    history=read_history(day,config.get('history_base_url'))
    models=list(dict.fromkeys([model]+config.get('fallback_models',[])))
    def run_stage(payload,stage,shape):
        for idx,m in enumerate(models):
            try: return ask(payload,m,stage,shape)
            except RuntimeError as exc:
                if idx==len(models)-1 or str(exc) not in ('Gemini HTTP 429','Gemini HTTP 500','Gemini HTTP 502','Gemini HTTP 503','Gemini HTTP 504','Gemini network unavailable'): raise
    # Only article IDs and evidence are sent, never the API key or URLs to the model.
    compact=[{**{k:r[k] for k in ('id','category','source','title','published_at')},'description':r['description'][:1100]} for r in rows]
    classified=classify(run_stage({'candidates':compact,'history':history_evidence(history)},'select',CLASS_SCHEMA),rows)
    print('Classified categories:',{c:sum(r['category']==c for r in classified) for c in CATEGORIES},flush=True)
    picks=reserve(classified)
    if len({r['category'] for r in picks})<3: raise ValueError('Insufficient diverse evidence; previous publication preserved')
    with ThreadPoolExecutor(max_workers=4) as pool: picks=list(pool.map(enrich,picks))
    picks=[r for r in picks if len(r['description'])>=65]
    evidence=[{k:r[k] for k in ('id','category','title','source','description','published_at','event','entity')} for r in picks]
    drafts=run_stage({'evidence':evidence},'write',WRITE_SCHEMA)
    reviewed=run_stage({'evidence':evidence,'drafts':drafts,'history':history_evidence(history)},'review',WRITE_SCHEMA)
    articles=validate(reviewed,picks,history)
    edition=dict(schema_version=1,edition_date=(day+dt.timedelta(days=1)).isoformat(),news_date=day.isoformat(),generated_at=dt.datetime.now(KST).isoformat(),articles=articles)
    out=Path(args.output); render(edition,out)
    (out/'history.json').write_text(json.dumps(([edition]+history)[:8],ensure_ascii=False,indent=2),encoding='utf-8')
if __name__=='__main__': main()
