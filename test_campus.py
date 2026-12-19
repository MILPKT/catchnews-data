import unittest
from datetime import date
from unittest.mock import patch

from bs4 import BeautifulSoup

import campus
from collect import event, parse


class CampusTest(unittest.TestCase):
    day = date(2026, 12, 18)
    url = 'https://mp.weixin.qq.com/s/public_example'

    def article(self, text):
        return campus.parse_article('活动预告｜社团音乐会', self.url, self.day, text, event)

    def test_performance_not_signup(self):
        item = self.article('报名时间：12月19日 彩排时间：12月20日 演出时间：12月21日（星期一）19：30—21：00 地点：南校园音乐厅')
        self.assertEqual((item['start'], item['time'], item['until'], item['area'], item['category']),
                         ('2026-12-21', '19:30', '21:00', '南校园', '演出'))

    def test_ambiguous_or_unrelated(self):
        for text in ['报名截止时间：12月23日 地点：南校园', '活动时间：12月32日 地点：南校园',
                     '活动时间：12月23日 地点：珠海校区', '活动时间：12月23日—25日 地点：南校园',
                     '活动时间：12月23日 活动时间：12月26日 地点：南校园']:
            self.assertIsNone(self.article(text))
        for title in ['社团展演回顾', '深圳校区音乐会', '合唱比赛圆满落幕']:
            self.assertFalse(campus.relevant(title))

    def test_club(self):
        item = self.article('将于2027年1月1日在广州校区南校园广场开展学生社团游园会活动。')
        self.assertEqual(('校园', '2027-01-01'), (item['category'], item['start']))
        item = self.article('演出时间：1月1日19:00 活动时间: 1月1日14:30—20:00 活动地点: 广州校区南校园广场')
        self.assertEqual(('2027-01-01', '14:30', '20:00'), (item['start'], item['time'], item['until']))

    def test_planned(self):
        item = self.article('学院拟于 2026年12月22日 在 广州北校园校友会堂 举办2027年新年晚会。初审为12月20日')
        self.assertEqual(('2026-12-22', '', '拟举办'), (item['start'], item['time'], item['status']))

    def test_humanities(self):
        html = '<div class="events"><h3><a href="/event/1">杏林人文讲座·音乐</a></h3><time datetime="2026-12-02T11:00:00Z"></time><p>地点：<span>北校园</span></p></div>'
        self.assertEqual(parse(('humanities', '学院', 'https://zssom.sysu.edu.cn/event'), html)[0]['time'], '19:00')

    @patch('campus.verified', return_value=[])
    def test_news_fallback_and_promotion(self, _):
        html = f'<a class="con" href="{self.url}?tracking=1" title="社团音乐会"><div class="g-info-d"><em>18</em>2026/12</div></a>'
        post, = campus.news(BeautifulSoup(html, 'html.parser'), '', self.day, None)
        self.assertEqual(post['link'], self.url)
        post['source'] = '新闻网'
        facts, notices = campus.enrich([], [post, post], self.day, lambda url:'环境异常', event)
        self.assertEqual((facts, notices), ([], [post]))
        self.assertEqual(campus.enrich([], notices, date(2026,12,28), None, event), ([], []))
        body = '<span id="js_name">艺术团</span><div id="js_content">演出时间：12月21日19:30 地点：南校园音乐厅</div>'
        facts, notices = campus.enrich([], notices, self.day, lambda url:body, event)
        self.assertFalse(notices)
        self.assertEqual((facts[0]['source'], facts[0]['start']), ('艺术团', '2026-12-21'))
        self.assertEqual(campus.enrich(facts, [post], self.day, None, event), ([], []))
