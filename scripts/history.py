"""Derive dashboard views from validated daily reports without mutating the archive."""
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit
import re
import unicodedata


BEIJING = timezone(timedelta(hours=8))
RANK_RISE = 5
HEAT_RISE_PERCENT = 20
LABELS = ('新增上榜', '榜单飙升', '掉榜离开榜单', '热度大幅上涨', '热度降温', '新晋入选', '昨日入选今日淘汰')


def normalized(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def identity(song):
    return normalized(song['title']), tuple(sorted(normalized(artist) for artist in song['artists']))


def local_time(value):
    try:
        moment = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=BEIJING)
    return moment.astimezone(BEIJING)


def chart_key(chart):
    url = urlsplit(chart['url'])
    path = url.path.rstrip('/')
    query = [(k, v) for k, v in parse_qsl(url.query)
             if k not in {'date', 'src', 'utm_source', 'utm_campaign', 'utm_medium'}]
    if url.hostname in {'www.billboard.com', 'billboard.com'}:
        path = re.sub(r'/\d{4}-\d{2}-\d{2}$', '', path)
    return (url.hostname, path, tuple(sorted(query)))


def daily_charts(report):
    charts = {}
    for chart in report['music']['charts']:
        if local_time(chart['captured_at']).date().isoformat() != report['date']:
            continue
        entries = {}
        for track in chart['tracks']:
            key = identity(track)
            if key not in entries or track['rank'] < entries[key]['rank']:
                entries[key] = track
        if entries:
            charts[chart_key(chart)] = (chart['name'], entries)
    return charts


def heat_readings(report):
    """Take the last actual Douyin hot-search snapshot for this Beijing date."""
    comparison = report.get('comparison')
    snapshots = comparison.get('hot_search_snapshots') if isinstance(comparison, dict) else None
    if not isinstance(snapshots, list):
        return {}
    latest, values = None, {}
    for snap in snapshots:
        if not isinstance(snap, dict):
            continue
        when = local_time(snap.get('source_time'))
        if not when or when.date().isoformat() != report['date'] or (latest and when < latest):
            continue
        readings = {}
        if not isinstance(snap.get('items'), list):
            continue
        for row in snap['items']:
            if not isinstance(row, dict):
                continue
            word, value = row.get('word'), row.get('hot_value')
            if isinstance(word, str) and word.strip() and type(value) is int and value >= 0:
                readings[normalized(word)] = (word.strip(), value)
        if readings:
            latest, values = when, readings
    return values


def post_key(url):
    parts = urlsplit(url)
    host = (parts.hostname or '').lower()
    path = parts.path.rstrip('/')
    if host in {'www.douyin.com', 'www.iesdouyin.com', 'm.douyin.com'}:
        match = re.fullmatch(r'/(?:share/)?video/(\d+)', path)
        if match:
            return 'douyin:' + match.group(1)
    if host in {'www.bilibili.com', 'm.bilibili.com', 'bilibili.com'}:
        match = re.fullmatch(r'/video/(BV[0-9A-Za-z]+|av[0-9]+)', path)
        if match:
            return 'bilibili:' + match.group(1)
    query = [(k, v) for k, v in parse_qsl(parts.query)
             if k not in {'share_source', 'share_token', 'share_app_id', 'spm_id_from', 'from', 'is_from_webapp'}
             and not k.startswith('utm_')]
    return host + path + '?' + urlencode(sorted(query))


def selected_videos(section, keys):
    rows = {}
    for key in keys:
        items = section.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and isinstance(item.get('url'), str) and isinstance(item.get('title'), str):
                rows[post_key(item['url'])] = item['title']
    return rows


def track_label(track):
    return track['title'] + (' · ' + '、'.join(track['artists']) if track['artists'] else '')


def changes(today, yesterday, charts, heat):
    day = today['date']
    prior = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    groups = {label: [] for label in LABELS}
    result = {'baseline': prior, 'available': yesterday is not None, 'groups': groups, 'notes': []}
    notes = result['notes']
    if yesterday is None:
        notes.append(f'缺少 {prior} 的日报，尚无昨日对比。')
        return result

    shared = charts[day].keys() & charts[prior].keys()
    for board in sorted(shared):
        name, current = charts[day][board]
        previous = charts[prior][board][1]
        # Compare only ranks observed on both days, including partial public lists.
        scope = {v['rank'] for v in current.values()} & {v['rank'] for v in previous.values()}
        for key, row in sorted(current.items(), key=lambda kv: kv[1]['rank']):
            rank = row['rank']
            prefix = f'{name} · {track_label(row)}'
            if key in previous:
                before = previous[key]['rank']
                if before - rank >= RANK_RISE:
                    groups[LABELS[1]].append(f'{prefix}（第 {before} → {rank}）')
            elif rank in scope:
                groups[LABELS[0]].append(f'{prefix}（第 {rank}）')
        for key, row in sorted(previous.items(), key=lambda kv: kv[1]['rank']):
            if key not in current and row['rank'] in scope:
                groups[LABELS[2]].append(f"{name} · {track_label(row)}（昨日第 {row['rank']}，今日未见于可比榜段）")
    notes.append(f'音乐按两天均有当日快照的 {len(shared)} 张榜逐榜比较。出入榜以共同可见榜段为限。')

    common = heat[day].keys() & heat[prior].keys()
    for key in sorted(common, key=lambda k: -abs(heat[day][k][1] - heat[prior][k][1])):
        title, value = heat[day][key]
        before = heat[prior][key][1]
        if before <= 0:
            if value > 0:
                notes.append(f'「{title}」热度从 0 升至 {value:,}，无法计算涨幅。')
            continue
        delta = value - before
        line = f'{title}（{before:,} → {value:,}，{delta / before:+.1%}）'
        if delta * 100 >= before * HEAT_RISE_PERCENT:
            groups[LABELS[3]].append(line)
        elif delta < 0:
            groups[LABELS[4]].append(line)
    notes.append(f'抖音热榜有 {len(common)} 个话题在两天都取得热度值。')

    new_sec, old_sec = today['videos'], yesterday['videos']
    keys = [k for k in ('items', 'hot') if isinstance(new_sec.get(k), list) and isinstance(old_sec.get(k), list)]
    if any(not sec['items'] and re.search('等待|待核|暂未取到|取数失败', sec.get('note', '')) for sec in (old_sec, new_sec)):
        keys = [k for k in keys if k != 'items']
    all_now, all_before = (selected_videos(sec, ('items', 'hot')) for sec in (new_sec, old_sec))
    now, before = (selected_videos(sec, keys) for sec in (new_sec, old_sec))
    groups[LABELS[5]].extend(title for key, title in now.items() if key not in all_before)
    groups[LABELS[6]].extend(title for key, title in before.items() if key not in all_now)
    expected = (old_sec.keys() | new_sec.keys()) & {'items', 'hot'}
    if set(keys) != expected:
        notes.append('视频仅比较两日都有选取结果的清单，缺数部分跳过。')
    return result


def prompts(report):
    cards, seen = [], set()
    directions = {'multi': '用一处观众能听出区别的唱法或配器做对照',
                  'rising': '从最容易记住的一句或一个节奏切入，用短句带观众学唱',
                  'bgm': '设计三次跟随节拍的画面切换，标明每次切换的听觉线索'}
    for group, direction in directions.items():
        for song in report['music']['groups'][group]:
            key = (normalized(song['title']), normalized(song['artist']))
            if key in seen:
                continue
            seen.add(key)
            title = f"{song['title']} · {song['artist']}"
            ranks = '、'.join(f"{r['label']}第 {r['rank']}" for r in song['ranks'][:3])
            text = (f"为我的抖音音乐账号写一条 25 秒竖屏短视频脚本，围绕{song['artist']}的《{song['title']}》创作。"
                    f"选曲依据为{report['date']}日报所收榜位（{ranks}）。{direction}。"
                    "给出第一句话、三个镜头、同期声或字幕，以及一个能让观众用自己的经历回答的结尾。")
            cards.append({'kind': '音乐', 'title': title, 'text': text})
    for item in report['topics']['items']:
        title = item['title']
        text = (f"围绕「{title}」为抖音创作者写一条 30 秒竖屏脚本。参考角度：{item['reason']}\n"
                f"代表作：{item['url']}\n先给一句与该话题有关的开场白，再按时间写画面、动作和口播。"
                "选择一位创作者独自能拍的场景，结尾给观众留一个接话的机会。")
        cards.append({'kind': '话题', 'title': title, 'text': text})
    return cards


def archive_analysis(reports):
    charts = {day: daily_charts(report) for day, report in reports.items()}
    heat = {day: heat_readings(report) for day, report in reports.items()}
    series, views = {}, {}
    for day in sorted(reports):
        for key, (word, value) in heat[day].items():
            line = series.setdefault(('heat', key), {'kind': '话题热度', 'name': word, 'points': {}})
            line['points'][day] = value
        for board, (label, tracks) in charts[day].items():
            for key, row in tracks.items():
                line = series.setdefault(('rank', board, key), {
                    'kind': '音乐榜位', 'name': f'{label} · {track_label(row)}', 'points': {}})
                line['points'][day] = row['rank']
        prior = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        views[day] = {'changes': changes(reports[day], reports.get(prior), charts, heat),
                      'prompts': prompts(reports[day])}
    return {'days': views, 'series': list(series.values())}


def summary_text(day, diff):
    lines = [f"今日变动概览 · {day}（对比 {diff['baseline']}）"]
    if diff['available']:
        for label, rows in diff['groups'].items():
            sample = '、'.join(rows[:3])
            if len(rows) > 3:
                sample += ' 等'
            lines.append(f'{label} {len(rows)}' + ('　' + sample if sample else ''))
    return '\n'.join(lines + diff['notes'])
