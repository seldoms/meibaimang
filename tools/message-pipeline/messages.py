"""把获准使用的微信 / 飞书消息导出归一化、去重、对账，并生成离线报表数据块。

只读取用户指定的本地导出文件，不连接任何账号，不联网，不写回平台。
输入输出契约见 references/data-contract.md。
"""

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


MAX_INPUT_BYTES = 32 * 1024 * 1024
MAX_ROWS = 200000
CANONICAL = ('message_id', 'platform', 'identity', 'conversation', 'timestamp',
             'sender_role', 'sender', 'kind', 'text', 'status', 'extra')
HEADER_ALIASES = {
    'message_id': ('message_id', 'msg_id', 'id', '消息id', '消息编号'),
    'platform': ('platform', 'source', '平台', '来源'),
    'identity': ('identity', '身份', '读取身份'),
    'conversation': ('conversation', 'chat', 'chat_id', 'session', '会话', '群', '群名'),
    'timestamp': ('timestamp', 'time', 'date', 'createtime', 'create_time', '时间', '日期', '发送时间'),
    'sender_role': ('sender_role', 'role', '角色', '发送角色'),
    'sender': ('sender', 'sender_id', '发送人', '发言人'),
    'kind': ('kind', 'type', 'msg_type', '类型', '消息类型'),
    'text': ('text', 'content', 'body', '正文', '内容'),
    'status': ('status', '状态'),
}
ROLE_ALIASES = {
    'self': 'self', '本人': 'self', '我': 'self', 'me': 'self',
    'other': 'other', '他人': 'other', '对方': 'other',
    'bot': 'bot', '机器人': 'bot', '应用': 'bot',
    'system': 'system', '系统': 'system',
    'unknown': 'unknown', '未知': 'unknown', '': 'unknown',
}
KIND_ALIASES = {
    'text': 'text', '文本': 'text', '1': 'text', 'post': 'text', 'rich_text': 'text',
    'image': 'image', '图片': 'image', '3': 'image', '34': 'image',
    'voice': 'voice', '语音': 'voice', 'audio': 'voice', '34_voice': 'voice',
    'file': 'file', '文件': 'file', '49_file': 'file',
    'video': 'video', '视频': 'video', '43': 'video',
    'card': 'card', '卡片': 'card', 'interactive': 'card', 'share_card': 'card',
    'system': 'system', '系统': 'system', '10000': 'system',
    'recalled': 'recalled', '撤回': 'recalled',
    'other': 'other', '其他': 'other',
}
CONTROLS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]')
PIPELINE_DIR = Path(__file__).resolve().parent
REPORT_SCRIPT = PIPELINE_DIR.parent.parent / 'skills' / 'recap-bundle' / 'scripts' / 'report.py'


class Rejected(Exception):
    pass


def read_text(path):
    try:
        raw = path.read_bytes()
    except OSError:
        raise Rejected(f'无法读取 {path}，请检查路径与权限。') from None
    if len(raw) > MAX_INPUT_BYTES:
        raise Rejected(f'{path} 超过 32 MiB，请按会话或月份分批导出。')
    try:
        return raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise Rejected(f'{path} 不是 UTF-8 文本，请先转换编码。') from None


def parse_timestamp(value, tz_name):
    text = str(value).strip()
    if not text:
        return None
    tz = ZoneInfo(tz_name)
    if re.fullmatch(r'[0-9]{10}', text):
        return datetime.fromtimestamp(int(text), timezone.utc).astimezone(tz)
    if re.fullmatch(r'[0-9]{13}', text):
        return datetime.fromtimestamp(int(text) / 1000, timezone.utc).astimezone(tz)
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y/%m/%d %H:%M:%S',
                '%Y/%m/%d %H:%M', '%Y-%m-%dT%H:%M:%S'):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=tz)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(tz)


def clean_cell(value):
    text = str(value).strip()
    if CONTROLS.search(text):
        raise Rejected('单元格含控制字符，请先清理导出文件。')
    return text.replace('|', '、').replace('｜', '、').replace('\t', ' ')


def normalize_role(value):
    key = str(value).strip().lower()
    if key not in ROLE_ALIASES:
        raise Rejected(f'无法识别的角色 "{value}"，请用 self/other/bot/system/unknown 或中文对应词。')
    return ROLE_ALIASES[key]


def normalize_kind(value):
    key = str(value).strip().lower()
    return KIND_ALIASES.get(key, 'other')


def from_canonical_csv(path, defaults):
    text = read_text(path)
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise Rejected(f'{path} 缺少表头。')
    lookup = {}
    for field in reader.fieldnames:
        key = field.strip().lower()
        for canonical, aliases in HEADER_ALIASES.items():
            if key in aliases:
                if canonical in lookup:
                    raise Rejected(f'{path} 的字段 "{field}" 与 "{lookup[canonical]}" 映射到同一列。')
                lookup[canonical] = field
    missing = [name for name in ('timestamp', 'conversation') if name not in lookup]
    if missing:
        raise Rejected(f'{path} 缺少必需列：{"、".join(missing)}。字段别名见数据契约。')
    rows = []
    for line, raw in enumerate(reader, 2):
        if len(rows) >= MAX_ROWS:
            raise Rejected(f'{path} 超过 {MAX_ROWS} 行，请分批处理。')
        record = {name: clean_cell(raw.get(lookup[name], '') or '')
                  for name in CANONICAL if name in lookup}
        for name, value in defaults.items():
            record.setdefault(name, value)
            if not record.get(name):
                record[name] = value
        record['sender_role'] = normalize_role(record.get('sender_role', ''))
        record['kind'] = normalize_kind(record.get('kind', ''))
        if record.get('status', '').strip().lower() in ('recalled', '撤回', 'deleted'):
            record['kind'] = 'recalled'
        record['_line'] = f'{path.name}:{line}'
        rows.append(record)
    return rows


def extract_feishu_text(body):
    content = body.get('content') if isinstance(body, dict) else None
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except json.JSONDecodeError:
            return content, 'text'
    if isinstance(content, dict):
        if 'text' in content:
            return str(content['text']), 'text'
        if 'title' in content or 'content' in content:
            parts = []
            if content.get('title'):
                parts.append(str(content['title']))
            blocks = content.get('content')
            if isinstance(blocks, list):
                for block in blocks:
                    if isinstance(block, list):
                        parts.append(''.join(str(node.get('text', ''))
                                             for node in block if isinstance(node, dict)))
            return '\n'.join(parts), 'text'
        return '', 'card'
    return '', 'other'


def from_feishu_json(path, defaults, self_ids):
    payload = json.loads(read_text(path))
    items = None
    if isinstance(payload, dict):
        data = payload.get('data') if isinstance(payload.get('data'), dict) else payload
        for key in ('items', 'messages', 'list'):
            if isinstance(data.get(key), list):
                items = data[key]
                break
    elif isinstance(payload, list):
        items = payload
    if items is None:
        raise Rejected(f'{path} 不是可识别的飞书消息列表（需要 items/messages 数组）。')
    rows = []
    for index, item in enumerate(items, 1):
        if len(rows) >= MAX_ROWS:
            raise Rejected(f'{path} 超过 {MAX_ROWS} 行，请分批处理。')
        if not isinstance(item, dict):
            raise Rejected(f'{path} 第 {index} 条不是对象。')
        sender = item.get('sender') or {}
        sender_id = str(sender.get('id') or sender.get('sender_id') or '')
        sender_type = str(sender.get('sender_type') or sender.get('id_type') or '')
        if sender_type in ('app', 'bot') or sender.get('sender_type') == 'app':
            role = 'bot'
        elif sender_id and sender_id in self_ids:
            role = 'self'
        elif sender_type == 'user' and sender_id:
            role = 'other'
        else:
            role = 'system' if not sender_id else 'unknown'
        text, kind = extract_feishu_text(item.get('body') or {})
        msg_type = str(item.get('msg_type') or '').lower()
        if msg_type in KIND_ALIASES:
            kind = KIND_ALIASES[msg_type]
        if item.get('deleted') is True:
            kind, text = 'recalled', ''
        rows.append({
            'message_id': clean_cell(item.get('message_id') or ''),
            'platform': defaults.get('platform', 'feishu'),
            'identity': defaults.get('identity', 'unknown'),
            'conversation': clean_cell(item.get('chat_id') or defaults.get('conversation', '')),
            'timestamp': clean_cell(item.get('create_time') or ''),
            'sender_role': role,
            'sender': clean_cell(sender_id),
            'kind': kind,
            'text': clean_cell(text),
            'status': 'recalled' if kind == 'recalled' else '',
            '_line': f'{path.name}#{index}',
        })
    return rows


def load_inputs(paths, fmt, defaults, self_ids):
    rows = []
    for path in paths:
        if fmt == 'feishu-json':
            rows.extend(from_feishu_json(path, defaults, self_ids))
        else:
            rows.extend(from_canonical_csv(path, defaults))
    return rows


def fingerprint(record):
    parts = [record.get(name, '') for name in
             ('platform', 'identity', 'conversation', 'timestamp', 'sender_role', 'sender', 'kind', 'text')]
    return hashlib.sha256('\x1f'.join(parts).encode()).hexdigest()


def reconcile(rows, tz_name):
    kept, seen_ids, seen_prints = [], {}, {}
    stats = {'input_rows': len(rows), 'duplicates': 0, 'id_conflicts': 0,
             'invalid_time': 0, 'no_conversation': 0}
    problems = []
    months = {}
    for record in rows:
        when = parse_timestamp(record.get('timestamp', ''), tz_name)
        if when is None:
            stats['invalid_time'] += 1
            problems.append(f"{record['_line']} 时间无法解析：{record.get('timestamp', '')!r}")
            continue
        if not record.get('conversation'):
            stats['no_conversation'] += 1
            problems.append(f"{record['_line']} 缺少会话标识")
            continue
        record['_when'] = when
        record['_month'] = when.strftime('%Y-%m')
        record['_day'] = when.strftime('%Y-%m-%d')
        key_id = (record.get('platform'), record.get('identity'), record.get('conversation'),
                  record.get('message_id'))
        print_key = fingerprint(record)
        if record.get('message_id'):
            if key_id in seen_ids:
                if seen_ids[key_id] == print_key:
                    stats['duplicates'] += 1
                    continue
                if print_key in seen_prints:
                    stats['duplicates'] += 1
                    continue
                if seen_ids[key_id] is not None:
                    stats['id_conflicts'] += 1
                    problems.append(f"{record['_line']} 与前一条同编号不同内容，两条都保留待核")
                    seen_ids[key_id] = None
                record['message_id'] = record['message_id'] + '#conflict'
            else:
                seen_ids[key_id] = print_key
        elif print_key in seen_prints:
            stats['duplicates'] += 1
            continue
        seen_prints.setdefault(print_key, record['_line'])
        kept.append(record)
        month = months.setdefault(record['_month'], {'days': set(), 'rows': 0})
        month['days'].add(record['_day'])
        month['rows'] += 1
    ordered = sorted(kept, key=lambda record: (record['_when'], record.get('conversation', ''),
                                               record.get('message_id', '')))
    return ordered, stats, problems, months


def build_metrics(ordered, months, coverage_by_month, source_label, evidence_prefix):
    lines = ['期间|来源|指标|数值|单位|覆盖|依据']
    role_counts = {}
    for record in ordered:
        key = (record['_month'], record['sender_role'])
        role_counts[key] = role_counts.get(key, 0) + 1
    role_names = {'self': '本人发言', 'other': '他人发言', 'bot': '机器人消息',
                  'system': '系统消息', 'unknown': '角色未明'}
    for month in sorted(months):
        coverage = coverage_by_month.get(month, '部分')
        evidence = f'{evidence_prefix}·{month} 归一化底稿 {months[month]["rows"]} 行'
        lines.append(f'{month}|{source_label}|消息总数|{months[month]["rows"]}|条|{coverage}|{evidence}')
        for role in ('self', 'other', 'bot', 'system', 'unknown'):
            count = role_counts.get((month, role), 0)
            if count:
                lines.append(f'{month}|{source_label}|{role_names[role]}|{count}|条|{coverage}|{evidence}')
        lines.append(f'{month}|{source_label}|有记录天数|{len(months[month]["days"])}|天|{coverage}|{evidence}')
    return lines


def build_findings(ordered, months, coverage_by_month, source_label, evidence_prefix):
    lines = ['发现|依据']
    self_by_month = {}
    for record in ordered:
        if record['sender_role'] == 'self':
            self_by_month[record['_month']] = self_by_month.get(record['_month'], 0) + 1
    complete = sorted(month for month in months if coverage_by_month.get(month) == '完整')
    for previous, current in zip(complete, complete[1:]):
        prev_month = datetime.strptime(previous, '%Y-%m')
        curr_month = datetime.strptime(current, '%Y-%m')
        if (curr_month.year - prev_month.year) * 12 + curr_month.month - prev_month.month != 1:
            continue
        before = self_by_month.get(previous, 0)
        after = self_by_month.get(current, 0)
        delta = after - before
        direction = '多' if delta >= 0 else '少'
        detail = f'{current} 本人发言比 {previous} {direction} {abs(delta)} 条'
        if before > 0:
            detail += f'（{delta / before:+.0%}）'
        else:
            detail += '（基期为零，只报差值）'
        lines.append(f'{detail}|{evidence_prefix}·{source_label} {previous} 与 {current} 本人发言行')
    partial = sorted(month for month in months if coverage_by_month.get(month) != '完整')
    if partial:
        lines.append(f'{"、".join(partial)} 覆盖不完整或未证实，只列实际读到的量，不参与完整月比较'
                     f'|{evidence_prefix}·覆盖登记')
    if not ordered:
        lines.append(f'本次没有可解析的消息，先核对导出格式与时间字段|{evidence_prefix}·对账日志')
    return lines


def write_new(path, content):
    if path.exists():
        raise Rejected(f'{path} 已存在，请换一个新路径，不覆盖既有文件。')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('x', encoding='utf-8') as stream:
            stream.write(content)
    except FileExistsError:
        raise Rejected(f'{path} 已存在，请换一个新路径。') from None
    except OSError:
        raise Rejected(f'无法写入 {path}，请检查目录权限。') from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', nargs='+', required=True, type=Path, help='获准使用的导出文件')
    parser.add_argument('--format', choices=('csv', 'feishu-json'), default='csv')
    parser.add_argument('--platform', default='', help='统一来源代号，如 微信工作群A')
    parser.add_argument('--identity', default='', help='读取身份代号，如 本人导出 / bot')
    parser.add_argument('--conversation', default='', help='单一会话导出时的会话代号')
    parser.add_argument('--tz', default='Asia/Shanghai')
    parser.add_argument('--self-id', action='append', default=[], help='飞书 JSON 中本人的 open_id，可多次')
    parser.add_argument('--coverage', default='', help='形如 2026-01:完整,2026-02:部分；未登记的月份一律记部分')
    parser.add_argument('--demo', action='store_true', help='虚构演示：每行依据加 虚构示例· 前缀')
    parser.add_argument('--out', required=True, type=Path, help='新输出目录，已存在则拒绝')
    options = parser.parse_args(argv)

    try:
        ZoneInfo(options.tz)
    except Exception:
        raise Rejected(f'未知时区 {options.tz}。') from None
    coverage_by_month = {}
    if options.coverage:
        for pair in options.coverage.split(','):
            month, _, level = pair.partition(':')
            month, level = month.strip(), level.strip()
            if not re.fullmatch(r'[0-9]{4}-[0-9]{2}', month) or level not in ('完整', '部分', '缺失'):
                raise Rejected('--coverage 需形如 2026-01:完整，取值限完整/部分/缺失。')
            coverage_by_month[month] = level
    defaults = {}
    if options.platform:
        defaults['platform'] = clean_cell(options.platform)
    if options.identity:
        defaults['identity'] = clean_cell(options.identity)
    if options.conversation:
        defaults['conversation'] = clean_cell(options.conversation)

    rows = load_inputs(options.input, options.format, defaults, set(options.self_id))
    ordered, stats, problems, months = reconcile(rows, options.tz)

    source_label = defaults.get('platform') or (ordered[0].get('platform') if ordered else '') or '未标注来源'
    identity_label = defaults.get('identity') or '身份未标注'
    if identity_label != '身份未标注':
        source_label = f'{source_label}·{identity_label}'
    evidence_prefix = '虚构示例' if options.demo else '对账底稿'

    out = options.out
    if out.exists():
        raise Rejected(f'{out} 已存在，请换一个新目录。')
    out.mkdir(parents=True)

    with (out / 'messages.normalized.csv').open('x', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('message_id', 'platform', 'identity', 'conversation', 'timestamp',
                         'sender_role', 'sender', 'kind', 'text', 'status', 'origin'))
        for record in ordered:
            writer.writerow([record.get('message_id', ''), record.get('platform', ''),
                             record.get('identity', ''), record.get('conversation', ''),
                             record['_when'].isoformat(timespec='seconds'), record['sender_role'],
                             record.get('sender', ''), record['kind'], record.get('text', ''),
                             record.get('status', ''), record['_line']])

    reconciliation = {
        'inputs': [str(path) for path in options.input],
        'format': options.format, 'timezone': options.tz,
        'source': source_label, 'identity': identity_label,
        'coverage_by_month': {month: coverage_by_month.get(month, '部分') for month in sorted(months)},
        'totals': {**stats, 'kept_rows': len(ordered)},
        'months': {month: {'rows': months[month]['rows'], 'days_with_records': len(months[month]['days'])}
                   for month in sorted(months)},
        'problems': problems[:200],
        'notice': '有记录天数不等于导出覆盖天数；覆盖是否完整须由本人按导出范围登记，未登记一律记部分。',
    }
    write_new(out / 'reconciliation.json', json.dumps(reconciliation, ensure_ascii=False, indent=2) + '\n')

    metric_lines = build_metrics(ordered, months, coverage_by_month, source_label, evidence_prefix)
    finding_lines = build_findings(ordered, months, coverage_by_month, source_label, evidence_prefix)
    data_block = '\n'.join(metric_lines + finding_lines) + '\n'
    write_new(out / 'report-data.txt', data_block)

    sys.path.insert(0, str(REPORT_SCRIPT.parent))
    try:
        import report as report_module
    except ImportError:
        raise Rejected('未找到随包报表脚本 skills/recap-bundle/scripts/report.py，请保持目录结构完整。') from None
    normalized = report_module.normalize(data_block.encode('utf-8'))
    page = report_module.render(report_module.read_template(), normalized)
    write_new(out / 'report.html', page)

    print(f'输入 {stats["input_rows"]} 行 → 保留 {len(ordered)} 行'
          f'（重复 {stats["duplicates"]}，时间无效 {stats["invalid_time"]}，'
          f'编号冲突 {stats["id_conflicts"]}，缺会话 {stats["no_conversation"]}）')
    print(f'输出目录：{out}')
    print('report.html 可直接用浏览器打开；reconciliation.json 是对账底稿，先核对再引用数字。')
    if problems:
        print(f'注意：{len(problems)} 条待核问题已写入 reconciliation.json。')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Rejected as error:
        sys.exit(str(error))
    except json.JSONDecodeError:
        sys.exit('JSON 解析失败，请确认导出文件完整。')
