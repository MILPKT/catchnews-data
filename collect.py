"""Produce a public index of Guangzhou event facts. No user data."""
import base64
import gzip
import io
import json
import re
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone, date
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
from uuid import uuid5, NAMESPACE_URL

from bs4 import BeautifulSoup
import campus

ROOT = Path(__file__).parent
CST = timezone(timedelta(hours=8))
SOURCES = json.loads((ROOT / 'sources.json').read_text('utf8'))
AREAS = {
    '南校园': '南校园|南校区|熊德龙|梁銶琚|South Campus',
    '东校园': '东校园|东校区|East Campus|地理学院大楼|计算机学院',
    '北校园': '北校园|北校区|North Campus',
    '天河': '天河区|天河体育中心|时尚天河|正佳|太古汇|天环广场|天河南|天河路|体育西路|天环购物|天河城广场',
    '越秀': '越秀区|动漫星城|北京路|东山口|越秀公园',
    '海珠': '海珠区|琶洲|乐峰广场|广州塔',
    '荔湾': '荔湾区|白鵝潭|白鹅潭|永庆坊|聚龙湾',
    '番禺': '番禺区|汉溪|番禺|广州南站|大学城',
    '白云': '白云区|白云山', '黄埔': '黄埔区', '南沙': '南沙区',
    '花都': '花都区', '增城': '增城区', '从化': '从化区'
}


def fetch(url):
    req = Request(url, headers={'User-Agent': 'CatchNews/1.0 (+https://github.com/MILPKT/catchnews-data)'})
    with urlopen(req, timeout=20) as r:
        data = r.read(5_000_000)
        if data.startswith(b'\x1f\x8b'):
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as compressed:
                data = compressed.read(5_000_000)
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return data.decode('gb18030', 'replace')


def region(place):
    for area in AREAS:
        if area + '区' in place and '校园' not in area:
            return area
    return next((area for area, pattern in AREAS.items() if re.search(pattern, place, re.I)), '广州其他')


def event(title, place, start, link, category, end=None, clock='', until='', **extras):
    stop = end or start
    if date.fromisoformat(start) > date.fromisoformat(stop) or not title.strip():
        return
    area = region(place.split('；')[0])
    if category in ['科研', '就业', '校园', '演出'] and area == '广州其他' and '广州' not in place:
        return
    if re.search('深圳|珠海|Shenzhen|Zhuhai', place.split('；')[0], re.I):
        return
    status = '已取消' if re.search('取消|停办', title) else '延期' if '延期' in title else ''
    return dict(id=uuid5(NAMESPACE_URL, link).hex, title=title.strip(), place=place.strip(),
                start=start, end=stop, time=clock, until=until, area=area,
                category=category, status=status, links=[link], **extras)


def city(html, url):
    data = json.JSONDecoder().raw_decode(html.split('const DATA = ', 1)[1])[0]
    for row in data['events']:
        if not row.get('start') or not row.get('end'):
            continue
        title = row['title']
        place = row.get('place') or ''
        hours = row.get('hours') or ''
        cat = {'anime': '二次元', 'art': '展览'}.get(row['cat'], '商场')
        if re.search('漫展|动漫|同人展|二次元', title):
            cat = '二次元'
        times = re.fullmatch(r'(?:每日)?\s*(\d{1,2}:\d\d)\s*[–—~-]\s*(\d{1,2}:\d\d)', hours)
        clock, until = (t.zfill(5) for t in times.groups()) if times else ('', '')
        if until > '23:59' or until < clock:
            clock = until = ''
        if not clock and row['start'] == row['end']:
            first = re.match(r'^(\d{1,2}:\d\d)\s*/', hours)
            if first:
                clock = first[1].zfill(5)
        note = row.get('note') or ''
        cost = re.search(r'(?:免费(?:入场|入园|参观)|免门票|(?:票价|门票)[：: ]*\d+(?:元|港币))', note)
        link = urljoin(url, 'events/' + row['id'].replace('_', '-') + '/')
        item = event(title, place, row['start'], link, cat, row['end'], clock, until,
                     description=hours, cost=cost[0] if cost else '')
        if item and (row.get('url') or '').startswith('https://'):
            item['links'].insert(0, row['url'])
        yield item


def academic(soup, url, humanities=False):
    rows = soup.select('.events' if humanities else '.articleinfo, .event-right')
    if not rows:
        raise ValueError('missing academic list')
    for row in rows:
        a = row.select_one('h3 a[href]')
        if humanities and (not a or '杏林人文讲座' not in a.get_text()):
            continue
        times = [datetime.fromisoformat(t['datetime']).astimezone(CST) for t in row.select('time[datetime]')]
        place = row.select_one('.location') or next((p.select_one('span') for p in row.select('p') if '地点' in p.text), None)
        if a and times and place:
            speaker = row.select_one('.speaker, .eventmain span') if not humanities else None
            yield event(a.get_text(strip=True), place.get_text(strip=True), str(times[0].date()),
                        urljoin(url, a['href']), '校园' if humanities else '科研', str(times[-1].date()), times[0].strftime('%H:%M'),
                        times[-1].strftime('%H:%M') if len(times)>1 else '',
                        description='主讲：'+speaker.get_text(strip=True) if speaker else '')


def career(html, url):
    # The public list is shipped as compressed HTML inside the page.
    fragments = [html]
    for line in html.splitlines():
        if 'replaceWith(Base64.decode(unzip' not in line:
            continue
        packed = re.search(r'unzip\("([A-Za-z0-9+/=]+)"', line)
        offsets = re.findall(r'substr\((\d+)', line)
        if packed and len(offsets) == 2:
            a, b = map(int, offsets)
            decoded = zlib.decompressobj().decompress(base64.b64decode(packed[1]), 2_000_000)
            fragments.append(base64.b64decode(decoded[a:]).decode()[b:])
    rows = BeautifulSoup(''.join(fragments), 'html.parser').select('ul.infoList.teachinList')
    if not rows:
        raise ValueError('missing career list')
    for row in rows:
        a = row.select_one('a[href]')
        t = re.search(r'(\d{4}-\d\d-\d\d)\s+(\d\d:\d\d)', row.get_text())
        if t and a and row.select_one('.span5'):
            yield event(a.get_text(strip=True), row.select_one('.span5').get_text(strip=True),
                        t[1], urljoin(url, a['href']), '就业', clock=t[2])


def announcements(soup, url, kind):
    if not soup.select('a[href]'):
        raise ValueError('no accessible links')
    seen = set()
    for a in soup.select('a[href]'):
        title = a.get_text(strip=True)
        link = urljoin(url, a['href'])
        if urlparse(link).hostname != urlparse(url).hostname or link in seen:
            continue
        if not re.search('预告|报名|招新|邀请|邀你|漫展|音乐会|演出', title) or re.search('回顾|举行了|落幕|圆满|总结|汇总|盘点|公示', title):
            continue
        if not re.search('/article/|/node/|\\.shtm', link):
            continue
        seen.add(link)
        doc = BeautifulSoup(fetch(link), 'html.parser')
        body = (doc.select_one('.field--name-body, .content-body, #content, article') or doc).get_text(' ', strip=True)
        when = re.search(r'(?:活动|演出|讲座|演唱会|漫展|展览|举办|开幕)(?:时间|日期)[：:\s]*(20\d\d)年(\d+)月(\d+)日(?:（周.）)?\s*(?:(\d{1,2}:\d\d)|[至—~-]\s*(?:(\d+)月)?(\d+)日)?', body)
        where = re.search(r'(?:地点|场馆)[：:\s]+([^\s。]{3,60})', body)
        if when and where:
            y,m,d,h,m2,d2 = when.groups()
            start = date(int(y),int(m),int(d))
            end = date(int(y),int(m2 or m),int(d2)) if d2 else start
            cat = '二次元' if kind=='expo' else '演出' if re.search('演出|音乐会|话剧', title) else '校园'
            extra = {}
            for k, label in [('deadline','报名截止时间'), ('signup','报名方式'), ('cost','费用')]:
                match = re.search(label+r'[：:\s]+([^。]{1,55})',body)
                if match:
                    extra[k] = match[1]
            yield event(title, where[1], str(start), link, cat, str(end), h.zfill(5) if h else '', **extra)
        if len(seen) >= 5:
            break


def parse(source, html):
    key, name, url = source
    if key == 'city':
        rows = city(html, url)
    elif key == 'career':
        rows = career(html, url)
    else:
        soup = BeautifulSoup(html, 'html.parser')
        if key in campus.BOARDS:
            rows = campus.boards(soup, key, url, datetime.now(CST).date(), fetch, event)
        elif key in campus.NEWS:
            rows = campus.news(soup, url, datetime.now(CST).date(), fetch)
        elif key in ('cse', 'gp', 'humanities'):
            rows = academic(soup, url, key == 'humanities')
        else:
            rows = announcements(soup, url, key)
    return [dict(e, source=name) for e in rows if e]


def collect(source):
    try:
        rows = parse(source, fetch(source[2]))
        print(source[0], len(rows))
        return rows
    except Exception as exc:
        print('::warning::', source[0], type(exc).__name__, str(exc)[:160])
        return None


def merge(previous, incoming, today):
    index = {e['id']:e for e in previous}
    for row in incoming:
        old = index.get(row['id'])
        if old and ((old['start'], old['end']) != (row['start'], row['end']) or
                    (old['time'] and row['time'] and old['time'] != row['time'])):
            row['status'] = row['status'] or '时间已调整'
        elif old and old.get('status') == '时间已调整' and not row['status']:
            row['status'] = old['status']
        index[row['id']] = row
    unique = {}
    for e in index.values():
        if e['end'] < str(today - timedelta(days=31)):
            continue
        title, place = [re.sub(r'[\W_]+', '', s).lower() for s in (e['title'], e['place'])]
        key = (title, place, e['start'], e['time'])
        if key in unique:
            current = unique[key]
            current['links'] = list(dict.fromkeys(current['links'] + e['links']))
            current['status'] = e['status'] or current['status']
        else:
            unique[key] = e
    return sorted(unique.values(), key=lambda e:(e['start'],e['time'],e['id']))


def publish(results, path):
    now = datetime.now(CST)
    snapshot = json.loads(path.read_text('utf8')) if path.exists() else {}
    previous = snapshot.get('events', [])
    incoming = [e for group in results if group for e in group]
    rows = [e for e in incoming if 'id' in e]
    if not rows:
        raise SystemExit('No usable sources; keeping previous snapshot')
    pending = [e for e in incoming if 'published' in e] + snapshot.get('notices', [])
    facts, notices = campus.enrich(rows + previous, pending, now.date(), fetch, event)
    data = dict(version=1, updated=now.isoformat(timespec='seconds'), notices=notices,
                failed=[s[1] for s,g in zip(SOURCES,results) if g is None],
                events=merge(previous,rows + facts,now.date()))
    path.parent.mkdir(exist_ok=True, parents=True)
    path.with_suffix('.tmp').write_text(json.dumps(data, ensure_ascii=False, indent=2), 'utf8')
    path.with_suffix('.tmp').replace(path)
    print('published', len(data['events']))


if __name__ == '__main__':
    with ThreadPoolExecutor(5) as pool:
        publish(list(pool.map(collect,SOURCES)), ROOT/'site/events.json')
