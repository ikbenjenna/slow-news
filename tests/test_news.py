import unittest, datetime as dt, tempfile, json
from pathlib import Path
from slow_news import target_day, shortlist, validate, render
class Tests(unittest.TestCase):
    def setUp(self):
        self.row=dict(id='a',category='경제·금융',source='Test',url='https://example.com/a',published_at='2026-12-13T12:00:00+09:00',title='Test title',description='Test description')
        self.item=dict(id='a',category='경제·금융',title='테스트 기사',summary='이 문장은 실제 뉴스가 아닌 프로그램 검증을 위한 가상의 테스트 문장입니다. 기사 출처와 본문이 정상적으로 저장되는지 확인하기 위한 문장입니다.')
    def test_day(self): self.assertEqual(str(target_day(dt.datetime(2026,12,13,21,25,tzinfo=dt.timezone.utc))),'2026-12-13')
    def test_duplicate(self): self.assertEqual(len(shortlist([self.row,self.row],42)),1)
    def test_bad_source(self):
        with self.assertRaises(ValueError): validate([dict(self.item,id='fake')],[self.row])
    def test_output(self):
        result=validate([self.item],[self.row]); self.assertEqual(result[0]['url'],self.row['url'])
        with tempfile.TemporaryDirectory() as d:
            render(dict(edition_date='2026-12-14',news_date='2026-12-13',articles=result),Path(d))
            self.assertEqual(json.loads((Path(d)/'latest.json').read_text())['articles'],result)
            self.assertIn('테스트 기사',(Path(d)/'index.html').read_text())

    def test_japan_source(self):
        with self.assertRaises(ValueError): validate([dict(self.item,category='Japan Today')],[self.row])
    def test_removed_category(self):
        with self.assertRaises(ValueError): validate([dict(self.item,category='국제정세')],[self.row])
    def test_japan_limit(self):
        rows=[dict(self.row,id=i,category='Japan Today') for i in ('a','b')]
        with self.assertRaises(ValueError): validate([dict(self.item,id=i,category='Japan Today') for i in ('a','b')],rows)

    def test_length_tolerance(self):
        item=dict(self.item,title='가'*35,summary='가'*145)
        self.assertEqual(len(validate([item],[self.row])),1)
    def test_skip_bad_length(self):
        other=dict(self.row,id='b')
        bad=dict(self.item,id='b',summary='짧음')
        self.assertEqual(len(validate([bad,self.item],[self.row,other])),1)
    def test_all_invalid(self):
        with self.assertRaises(ValueError): validate([dict(self.item,summary='짧음')],[self.row])
