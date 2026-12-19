import unittest
from datetime import date
from collect import event, merge, parse, SOURCES


class Tests(unittest.TestCase):
    def setUp(self):
        self.day = date(2026,12,31)
        self.a = event('活动 A', '正佳广场', '2026-12-31', 'https://example.com/a', '展览', '2027-01-02')

    def test_dedup(self):
        b = dict(self.a,id='b',title='活动A',links=['https://example.com/b'])
        out = merge([], [self.a,b],self.day)
        self.assertEqual(len(out),1)
        self.assertEqual(len(out[0]['links']),2)

    def test_reschedule(self):
        changed = dict(self.a,start='2027-01-01')
        out = merge([self.a],[changed],self.day)
        self.assertEqual(out[0]['status'],'时间已调整')
        self.assertEqual(len(out),1)
        self.assertEqual(merge(out, [dict(changed,status='已取消')],self.day)[0]['status'],'已取消')

    def test_adding_missing_time_is_not_a_reschedule(self):
        out = merge([self.a],[dict(self.a,time='10:30')],self.day)
        self.assertEqual(out[0]['status'],'')

    def test_academic(self):
        html = '<div class="articleinfo"><h3><a href="/event/2">AI</a></h3><p class="location">东校园</p><time datetime="2026-12-31T17:30:00Z"></time></div>'
        item = parse(SOURCES[0],html)[0]
        self.assertEqual((item['start'],item['time']),('2027-01-01','01:30'))
        self.assertFalse(parse(SOURCES[0],html.replace('东校园','珠海校区')))

    def test_previous_snapshot(self):
        self.assertEqual(merge([self.a],[],self.day),[self.a])
        self.assertFalse(merge([self.a],[],date(2027,3,5)))
