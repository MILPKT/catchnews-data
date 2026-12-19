"""Campus calendars, student associations and public WeChat referrals."""
import json
import re
from datetime import date, timedelta, time
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup

BOARDS = {'societies', 'culture', 'ensemble', 'practice', 'art_youth', 'physics',
          'medicine', 'science'}
NEWS = {'departments', 'faculties'}
WECHAT = re.compile(r'https://mp\.weixin\.qq\.com/s/[\w-]+', re.ASCII)
ART = r'音乐会|音乐节|演出|话剧|舞剧|歌剧|戏剧|晚会|合唱|舞会|歌会|演奏会|艺术团|草地音乐|专场演唱|文艺汇演'
INTEREST = ART + r'|社团|招新|游园会|嘉年华|艺术节|文化节|市集|社联|百团大战'
SKIP = r'深圳|珠海|回顾|圆满|落幕|成功举办|总结|纪实|风采展示|顺利|闭幕|获奖|公示|举行了|举办了|已结束|如约而至|走进中大|斩获|喜报'
DAY = r'(?:(20\d\d)年)?(\d{1,2})月(\d{1,2})日'
CLOCK = r'((?:[01]?\d|2[0-3]):[0-5]\d)'
SLOT = re.compile(r'(活动|演出|演奏|音乐会|晚会|举办|开演|演唱会|演出活动|(?<!\S))(?:时间|日期)[:\s]*'
                  + DAY + r'(?:\s*[（(]?(?:星期|周)[一二三四五六日天][）)]?)?'
                  r'\s*(?:上午|下午|晚上|晚)?\s*' + CLOCK + r'?(?:\s*[至—–~-]\s*' + CLOCK + r')?')
VENUE = re.compile(r'(?:活动|演出|举办|音乐会|晚会|(?<!\S))地点[:\s]+([^\s。，；]{3,60})')
PLAN = re.compile(r'(拟于|将于)\s*' + DAY + r'\s*在\s*([^。，；]{3,45}?)\s*(?:举办|举行|开展)\s*([^。，；！]{2,60})')


def relevant(title):
    if re.search(SKIP, title):
        return False
    return bool(re.search(INTEREST, title) and
                ('社团' not in title or re.search(ART + '|邀请|招募|招新|报名|预告|游园|文化节|市集|体验|开放日|嘉年华', title)))


def candidate(title, link, published):
    return dict(title=title, link=link, published=str(published))


def parse_article(title, link, published, text, event):
    """Only a labelled slot or explicit sentence can supply an event date."""
    body = re.sub(r'\s+', ' ', text.replace('：', ':')).strip()
    plans = [m for m in PLAN.finditer(body) if relevant(m[6])]
    if len(plans) > 1:
        return
    tentative = False
    if plans:
        verb, year, month, day, place, title = plans[0].groups()
        tentative = verb == '拟于'
        clock = until = ''
    else:
        if '共青团工作要点' in title:
            return
        slots = list(SLOT.finditer(body))
        primary = [m for m in slots if m[1] == '活动'] or slots
        venues = list(VENUE.finditer(body))
        if len(primary) != 1 or len(venues) != 1:
            return
        slot = primary[0]
        _, year, month, day, clock, until = slot.groups()
        if re.match(r'\s*(?:至|到|[—–~-])', body[slot.end():]):
            return  # ambiguous date range
        place = venues[0][1]
        clock, until = (v.zfill(5) if v else '' for v in (clock, until))
        if clock and clock < '12:00' and re.search('下午|晚上|晚[0-9]', slot[0]):
            clock = str(int(clock[:2])+12) + clock[2:]
            until = ''
        if until and until <= clock:
            until = ''
        title = re.sub(r'^(?:青年之窗|活动预告|演出预告|预告)\s*[|｜:：]\s*', '', title)
        title = re.sub(r'(嘉年华|晚会)招募$', r'\1', title)
    try:
        start = date(int(year or published.year), int(month), int(day))
        if not year and published.month == 12 and start.month == 1:
            start = start.replace(year=start.year+1)
    except ValueError:
        return
    if not published <= start <= published + timedelta(days=180):
        return
    if not re.search('广州|[东南北]校[园区]|熊德龙|梁銶琚', place):
        return
    category = '演出' if re.search(ART, title) else '校园'
    item = event(title, place, str(start), link, category, clock=clock, until=until)
    if item and tentative:
        item.update(status=item['status'] or '拟举办', description='主办方公布的是拟定安排，场次与入场要求请以最新通知为准。')
    return item


def boards(soup, key, url, today, fetch, event):
    seen = set()
    for page in range(2 if key == 'medicine' else 1):
        if page:
            try:
                soup = BeautifulSoup(fetch(url+'?page=1'), 'html.parser')
            except Exception as exc:
                print('::warning::', key, 'page 2', type(exc).__name__)
                break
        anchors = soup.select('a[href^="/article/"]')
        if not anchors and not page:
            raise ValueError('missing campus list')
        for a in anchors:
            link = urljoin(url, a['href'])
            title = re.sub(r'^\d{4}-\d\d-\d\d\s*', '', a.get_text(' ', strip=True))
            bulletin = key == 'science' and '共青团工作要点' in title
            if link in seen or not (relevant(title) or bulletin) or not re.fullmatch(r'/article/\d+', a['href']):
                continue
            box = a.find_parent(class_='list-page') or a
            stamp = box.select_one('time[datetime]')
            if not stamp:
                continue
            published = date.fromisoformat(stamp['datetime'][:10])
            if not 0 <= (today-published).days <= 75:
                continue
            seen.add(link)
            try:
                doc = BeautifulSoup(fetch(link), 'html.parser')
                body = doc.select_one('.field--name-body') or doc.select_one('.node--type-article, article')
                row = parse_article(title, link, published, body.get_text(' ', strip=True), event) if body else None
                if row:
                    yield row
                elif re.search('预告|邀你|来啦|报名|招新|抢票', title):
                    yield candidate(title, link, published)
            except Exception as exc:
                print('::warning::', key, 'article', type(exc).__name__)
            if len(seen) >= 5:
                return


def news(soup, url, today, fetch):
    for page in range(5):
        anchors = soup.select('a.con[title][href]')
        if not anchors and not page:
            raise ValueError('missing news list')
        for a in anchors:
            title = a['title'].strip()
            link = a['href'].split('?')[0]
            if not WECHAT.fullmatch(link) or not relevant(title):
                continue
            stamp = a.select_one('.g-info-d')
            m = stamp and re.fullmatch(r'(\d{1,2})(20\d\d)/(\d\d)', stamp.get_text(strip=True))
            if m:
                published = date(int(m[2]), int(m[3]), int(m[1]))
                if 0 <= (today-published).days < 10:
                    yield candidate(title, link, published)
        nxt = soup.find('a', string='下页')
        if not nxt or page == 4:
            break
        url = urljoin(url, nxt['href'])
        if not re.fullmatch(r'https://www\.sysu\.edu\.cn/news/(?:dzdt|yxdt1)/\d+\.htm', url):
            break
        try:
            soup = BeautifulSoup(fetch(url), 'html.parser')
        except Exception as exc:
            print('::warning::', 'news page', type(exc).__name__)
            break


def verified(today, event, fetch):
    for fact in json.loads(Path(__file__).with_name('verified.json').read_text('utf8')):
        if date.fromisoformat(fact['start']) < today - timedelta(days=31):
            continue
        if not WECHAT.fullmatch(fact['link']):
            raise ValueError('Expected public article permalink')
        if fact.get('time'):
            time.fromisoformat(fact['time'])
        if fact['start'] >= str(today):
            try:
                doc = BeautifulSoup(fetch(fact['link']), 'html.parser')
                if not doc.select_one('#js_content'):
                    print(fact['source'], 'article unavailable; using verified poster facts')
                else:
                    print(fact['source'], 'article accessible')
                    author = doc.select_one('#js_name')
                    if author and author.get_text(strip=True) != fact['source']:
                        print('::warning::Check publisher for', fact['link'])
            except Exception as exc:
                print(fact['source'], type(exc).__name__, 'using verified poster facts')
        yield event(fact['title'], fact['place'], fact['start'], fact['link'], fact['category'],
                    clock=fact.get('time', ''), source=fact['source'], description='据主办方发布的活动海报人工核对。')


def enrich(rows, pending, today, fetch, event):
    """Keep unresolved referrals separate, even if WeChat returns a challenge page."""
    facts = [e for e in verified(today, event, fetch) if e]
    known = {url for e in rows + facts for url in e['links']}
    refs = {}
    for post in sorted(pending, key=lambda p: p['published'], reverse=True):
        if post['link'] not in known and 0 <= (today-date.fromisoformat(post['published'])).days < 10:
            refs.setdefault(post['link'], post)
    notices = {}
    probes = 0
    for post in refs.values():
        link = post['link']
        if WECHAT.fullmatch(link) and probes < 5:
            probes += 1
            try:
                doc = BeautifulSoup(fetch(link), 'html.parser')
                body = doc.select_one('#js_content')
                if body:
                    account = doc.select_one('#js_name')
                    if account and account.get_text(strip=True):
                        post['source'] = account.get_text(strip=True)
                    item = parse_article(post['title'], link, date.fromisoformat(post['published']),
                                         body.get_text(' ', strip=True), event)
                    if item:
                        facts.append(dict(item, source=post['source']))
                        continue
                    if re.search('珠海校区|深圳校区', body.get_text()):
                        continue
                else:
                    print('WeChat article unavailable; keeping public referral', link)
            except Exception as exc:
                print('WeChat', type(exc).__name__)
        notices.setdefault(re.sub(r'\W+', '', post['title']), post)
    confirmed = {re.sub(r'\W+', '', e['title']) for e in rows + facts}
    return facts, [v for k,v in notices.items() if k not in confirmed][:20]
