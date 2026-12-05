"""Draft annotations and same-day editorial overrides."""
from datetime import date, timedelta
import json
from pathlib import Path
import re

from history import chart_key, daily_charts, heat_readings, identity, local_time, normalized, post_key, RANK_RISE, HEAT_RISE_PERCENT

RULE_FILE = Path(__file__).resolve().parents[1] / 'references' / 'tag-rules.yaml'
CATEGORIES = ('创作适配', '风险提示', '热度趋势', '版本属性')
SIGNALS = {'multi_board', 'top_ten', 'verified_stats', 'incomplete_stats', 'unchecked',
           'rank_up', 'rank_down', 'heat_up', 'heat_down', 'likes_up'}


def load_rules(path=RULE_FILE):
    try:
        import yaml
    except ImportError as exc:
        raise ValueError('读取标签规则需要 PyYAML，请在运行脚本的 Python 环境安装 PyYAML。') from exc
    try:
        rules = yaml.safe_load(Path(path).read_text(encoding='utf-8'))
    except yaml.YAMLError as exc:
        raise ValueError(f'标签规则 YAML 有误：{exc}') from exc
    if not isinstance(rules, dict) or not isinstance(rules.get('rules'), list):
        raise ValueError('标签规则需要 base_score 和 rules。')
    kinds = set(('music', 'topic', 'video'))
    base = rules.get('base_score')
    if not isinstance(base, dict) or any(type(base.get(k)) is not int for k in kinds):
        raise ValueError('base_score 需要三种条目各自的整数起分。')
    names = set()
    for rule in rules['rules']:
        if (not isinstance(rule, dict) or not isinstance(rule.get('tag'), str)
                or not rule['tag'].strip() or rule['tag'] in names or rule.get('category') not in CATEGORIES
                or rule.get('confidence') not in ('high', 'medium', 'low')
                or type(rule.get('score')) is not int or not set(rule.get('kinds', kinds)) <= kinds
                or not (rule.get('signal') or rule.get('pattern'))
                or ('signal' in rule and rule['signal'] not in SIGNALS)):
            raise ValueError(f'标签规则无效或重名：{rule}')
        names.add(rule['tag'])
        if 'pattern' in rule:
            try:
                rule['pattern'] = re.compile(rule['pattern'], re.I)
            except (TypeError, re.error) as exc:
                raise ValueError(f"{rule['tag']} 的匹配表达式无效") from exc
    return rules


def report_items(report):
    for group in ('multi', 'rising', 'bgm'):
        songs = report['music']['groups'][group]
        for song in songs:
            yield 'music', group, song, None
    for chart in report['music']['charts']:
        for song in chart['tracks']:
            yield 'music', chart['name'], song, chart
    for item in report['topics']['items']:
        yield 'topic', '入选话题', item, None
    for key, name in [('items', '可复拍视频'), ('hot', '热门视频')]:
        for item in report['videos'].get(key) or []:
            if isinstance(item, dict) and isinstance(item.get('url'), str) and isinstance(item.get('title'), str):
                yield 'video', name, item, None


def music_id(item):
    return identity(item) if 'artists' in item else identity({'title': item['title'], 'artists': item['artist'].split('、')})


def row_key(kind, item, chart):
    if kind == 'music':
        return kind, chart_key(chart) if chart else None, music_id(item)
    return kind, post_key(item['url'])


def archive_context(day, workspace=None):
    workspace = Path(workspace or '.')
    if not (workspace / '日报归档').is_dir() and (workspace / '音乐热点' / '日报归档').is_dir():
        workspace = workspace / '音乐热点'
    def read(key):
        file = workspace / '日报归档' / (key + '.json')
        return json.loads(file.read_text(encoding='utf-8-sig')) if file.is_file() else None
    return read((date.fromisoformat(day) - timedelta(days=1)).isoformat()), read(day)


def meta(category, source, confidence):
    return dict(category=category, source=source, confidence=confidence, needs_review=source == 'llm-assist')


def editorial(item):
    """Recover edits made directly to tags, even if provenance was left untouched."""
    tags = item.get('tags', [])
    if not isinstance(tags, list) or not all(isinstance(t, str) and t.strip() for t in tags):
        raise ValueError('tags 应为非空标签名组成的数组。')
    state = item.get('tag_state') or {}
    previous = set(state.get('applied', []))
    blocked = (set(state.get('excluded', [])) | (previous - set(tags))) - set(tags)
    fixed = {}
    for tag in tags:
        info = (item.get('tag_confidence') or {}).get(tag, {})
        source = info.get('source')
        if source == 'llm-assist':
            fixed[tag] = meta(info.get('category', CATEGORIES[0]), source, 'low')
        elif source == 'manual' or tag not in previous:
            fixed[tag] = meta(info.get('category', CATEGORIES[0]), 'manual', 'high')
    return fixed, blocked


def verified_delta(item, prior, today, yesterday):
    if not prior or not yesterday:
        return False
    readings = []
    for row, day in ((item, today), (prior, yesterday)):
        stamp = local_time(row.get('checked_at'))
        if not stamp or stamp.date().isoformat() != day or (row.get('source_date') and row['source_date'] != day):
            return False
        number = re.fullmatch(r'(\d+(?:\.\d+)?)(万|亿)?', str(row.get('likes', '')).replace(',', '').replace(' ', ''))
        if not number:
            return False
        readings.append(float(number[1]) * {None: 1, '万': 10000, '亿': 100000000}[number[2]])
    return readings[0] > readings[1]


def apply_auto_tags(item, kind, signals, config, saved=None, llm_assist=False):
    text = ' '.join(str(item.get(k) or '') for k in ('title', 'summary', 'reason', 'evidence', 'angle'))
    matched = {}
    weights = {}
    categories = {}
    for rule in config['rules']:
        tag = rule['tag']
        categories[tag] = rule['category']
        weights[tag] = rule['score']
        if kind not in rule.get('kinds', ('music', 'topic', 'video')):
            continue
        if rule.get('signal') and rule['signal'] not in signals:
            continue
        field = item['title'] if rule['category'] == '版本属性' else text
        if 'pattern' in rule and not rule['pattern'].search(field):
            continue
        matched[tag] = meta(rule['category'], 'rule', rule['confidence'])
    fixed, blocked = editorial(saved or {})
    current, deleted = editorial(item)
    for t in deleted:
        fixed.pop(t, None)
    blocked = (blocked | deleted) - current.keys()
    for tag, info in current.items():
        if info['source'] == 'manual' or fixed.get(tag, {}).get('source') != 'manual':
            fixed[tag] = info
    if llm_assist:
        for proposal in item.get('llm_suggestions', []):
            if not isinstance(proposal, dict) or proposal.get('category') not in CATEGORIES:
                raise ValueError('llm_suggestions 每条需要 tag 和有效 category。')
            tag = proposal.get('tag')
            if not isinstance(tag, str) or not tag.strip():
                raise ValueError('LLM 候选标签名不能为空。')
            if tag not in matched and tag not in blocked:
                fixed.setdefault(tag, meta(proposal['category'], 'llm-assist', 'low'))
    for tag, info in fixed.items():
        if info['source'] == 'manual' or tag not in matched:
            info['category'] = categories.get(tag, info['category'])
            matched[tag] = info
    for tag in blocked:
        matched.pop(tag, None)
    item['tags'] = list(matched)
    item['tag_confidence'] = matched
    score = config['base_score'][kind] + sum(weights.get(t, 0) for t, m in matched.items() if not m['needs_review'])
    item['score'] = max(0, min(10, score))
    item['tag_state'] = {'applied': list(matched), 'excluded': sorted(blocked)}


def tag_report(report, previous=None, existing=None, config=None, llm_assist=False):
    config = config or load_rules()
    today = report['date']
    prior_day = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    if previous and previous['date'] != prior_day:
        raise ValueError('趋势对比需要前一自然日的日报。')
    old_charts = daily_charts(previous) if previous else {}
    new_charts = daily_charts(report)
    today_heat = heat_readings(report)
    prior_heat = heat_readings(previous) if previous else {}
    old_rows = {row_key(k, v, c):v for k, _, v, c in report_items(previous)} if previous else {}
    same_day = {}
    if existing:
        for kind, section, item, chart in report_items(existing):
            same_day.setdefault(row_key(kind, item, chart), {})[section] = item
    for kind, section, item, chart in report_items(report):
        key = row_key(kind, item, chart)
        signals = set()
        if kind == 'music':
            ranks = [(chart_key(chart), item['rank'])] if chart else [
                (chart_key(r), r['rank']) for r in item['ranks']]
            if any(rank <= 10 for _, rank in ranks):
                signals.add('top_ten')
            if len({b for b, _ in ranks}) >= 2:
                signals.add('multi_board')
            if item.get('playback') == 'unchecked':
                signals.add('unchecked')
            for board, rank in ranks:
                song = music_id(item)
                yesterday = old_charts.get(board, ('', {}))[1].get(song)
                observed = new_charts.get(board, ('', {}))[1].get(song)
                if yesterday and observed and observed['rank'] == rank:
                    change = yesterday['rank'] - rank
                    if change >= RANK_RISE:
                        signals.add('rank_up')
                    if change <= -RANK_RISE:
                        signals.add('rank_down')
        elif kind == 'topic':
            words = [item['heat_word']] if item.get('heat_word') else [item['title'], *item['title'].split('·')]
            matches = {normalized(w) for w in words} & today_heat.keys() & prior_heat.keys()
            if len(matches) == 1:
                word = matches.pop()
                before, after = prior_heat[word][1], today_heat[word][1]
                if before and (after-before)*100 >= before*HEAT_RISE_PERCENT:
                    signals.add('heat_up')
                if after < before:
                    signals.add('heat_down')
        else:
            complete = all(item.get(k) is not None and item.get(k) != '' for k in ('likes','comments','saves','shares'))
            signals.add('verified_stats' if complete and item.get('checked_at') else 'incomplete_stats')
            if verified_delta(item, old_rows.get(key), today, prior_day):
                signals.add('likes_up')
        copies = same_day.get(key, {})
        saved = copies.get(section)
        if saved is None and len(copies) == 1:
            saved = next(iter(copies.values()))
        apply_auto_tags(item, kind, signals, config, saved, llm_assist)
    return report
