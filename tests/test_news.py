import unittest, datetime as dt, tempfile, json
from pathlib import Path
from unittest.mock import patch
from slow_news import target_day, shortlist, classify, reserve, validate, render, allowed_article, read_history, CATEGORIES
E,T,P,J=CATEGORIES
class Tests(unittest.TestCase):
    def row(self,i,c,title,entity=None,ai=False):
        r=dict(id=str(i),category=c,source='Test',url='https://example.com/'+str(i),published_at='2026-12-13T12:00:00+09:00',title=title,description='확인 가능한 원문 자료입니다. '*10)
        if entity: r.update(entity=entity,event='event'+str(i),ai=ai,score=90)
        return r
    def draft(self,r,title=None): return dict(id=r['id'],title=title or r['title'],summary='기관이 새로운 정책을 발표했다. 기존 정책과 달라지는 내용과 적용 대상 및 일정이 발표 자료에 구체적으로 포함되어 있다.')
    def classification(self,r,c=None,entity='test',ai=False,local=True): return dict(id=r['id'],category=c or r['category'],entity=entity,event='event'+r['id'],ai=ai,japan_local=local,score=90)
    def diverse(self): return [self.row(1,E,'한국은행 금리 결정','bok'),self.row(2,T,'앤트로픽 신규 모델','anthropic',True),self.row(3,P,'항공 마일리지 변경','airline'),self.row(4,J,'일본 임금 인상','japanlabour')]
    def test_day(self): self.assertEqual(str(target_day(dt.datetime(2026,12,13,21,25,tzinfo=dt.timezone.utc))),'2026-12-13')
    def test_duplicate(self):
        r=self.diverse()[0]; self.assertEqual(len(shortlist([r,r],48)),1)
    def test_ai_not_economy(self):
        r=self.row(1,E,'Anthropic raises investment'); self.assertEqual(classify([self.classification(r)], [r]),[])
    def test_japan_foreign_ai(self):
        r=self.row(1,J,'Anthropic releases AI model'); self.assertEqual(classify([self.classification(r)], [r]),[])
    def test_japan_local_required(self):
        r=self.row(1,J,'Japan wage growth'); self.assertEqual(classify([self.classification(r,local=False)], [r]),[])
    def test_entity_alias(self):
        r=self.row(1,T,'Anthropic launches model'); self.assertEqual(classify([self.classification(r,entity='different')],[r])[0]['entity'],'anthropic')
    def test_diverse(self):
        rows=self.diverse(); out=validate([self.draft(r) for r in rows],rows); self.assertEqual(set(a['category'] for a in out),set(CATEGORIES))
    def test_ai_only_rejected(self):
        rows=[self.row(i,T,'인공지능 모델 '+str(i),'e'+str(i),True) for i in range(5)]
        with self.assertRaises(ValueError): validate([self.draft(r) for r in rows],rows)
    def test_same_entity_dedup(self):
        rows=self.diverse()+[self.row(5,T,'앤트로픽 투자 확대','anthropic',True)]; out=validate([self.draft(r) for r in rows],rows); self.assertEqual(sum(a['entity']=='anthropic' for a in out),1)
    def test_same_event_dedup(self):
        rows=self.diverse(); rows.append(dict(self.row(5,P,'항공사 고객 전략','other'),event=rows[2]['event'])); out=validate([self.draft(r) for r in rows],rows); self.assertEqual(sum(a['event']==rows[2]['event'] for a in out),1)
    def test_ai_cap_and_category_caps(self):
        rows=self.diverse()+[self.row(i,T,'인공지능 모델 '+str(i),'e'+str(i),True) for i in range(5,9)]; out=validate([self.draft(r) for r in rows],rows); self.assertLessEqual(sum(a['ai'] for a in out),2)
    def test_reserve_diverse(self):
        rows=self.diverse()+[self.row(i,T,'앤트로픽 모델 '+str(i),'anthropic',True) for i in range(5,9)]; self.assertEqual(sum(r['entity']=='anthropic' for r in reserve(rows)),1)
    def test_invalid_draft_replaced(self):
        rows=self.diverse(); rows.append(self.row(5,E,'환율 동향','fx')); drafts=[self.draft(r) for r in rows]; drafts[0]['summary']='짧음'; out=validate(drafts,rows); self.assertTrue(any(a['entity']=='fx' for a in out))
    def test_prior_url_excluded(self):
        rows=self.diverse(); history=[{'articles':[{'url':rows[0]['url'],'title':rows[0]['title']}]}]; out=validate([self.draft(r) for r in rows],rows,history); self.assertNotIn(rows[0]['url'],[a['url'] for a in out])
    def test_allowlist(self):
        self.assertTrue(allowed_article('https://www.cnbc.com/a')); self.assertFalse(allowed_article('https://cnbc.com.evil.invalid/a')); self.assertFalse(allowed_article('http://www.cnbc.com/a'))
    def test_render(self):
        rows=self.diverse(); out=validate([self.draft(r) for r in rows],rows)
        with tempfile.TemporaryDirectory() as d:
            render(dict(schema_version=1,edition_date='2026-12-14',news_date='2026-12-13',articles=out),Path(d)); self.assertEqual(json.loads((Path(d)/'latest.json').read_text())['articles'],out); self.assertIn('한국은행',(Path(d)/'index.html').read_text())
if __name__=='__main__': unittest.main()
