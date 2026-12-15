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
from html.parser import HTMLParser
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
WECHAT_HTML_KINDS = {
    '1': 'text', '3': 'image', '34': 'voice', '43': 'video', 'video': 'video',
    '42': 'card', 'channels': 'card', '47': 'other', '48': 'other',
    '10000': 'system',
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
                '%Y/%m/%d %H:%M', '%Y-%m-%dT%H:%M:%S',
                '%Y-%m-%d %I:%M:%S %p', '%Y/%m/%d %I:%M:%S %p'):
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


class WechatHtmlParser(HTMLParser):
    """解析 WechatExporter（BlueMatthew）HTML 导出，只认已渲染的消息块。"""

    VOID_TAGS = {'img', 'br', 'input', 'source', 'meta', 'link', 'hr'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.session = ''
        self.msg = None
        self.msg_depth = 0
        self.span_kind = None
        self.nt_parts = []
        self.text_parts = []
        self.refer_parts = []
        self.card_name = []
        self.file_parts = []
        self.messages = []
        self.async_pages = False
        self.has_async_data = False
        self.onscroll_mode = False
        self.in_script = False
        self.script_parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID_TAGS:
            if tag == 'br' and self.msg is not None and self.span_kind == 'text':
                self.text_parts.append('\n')
            return
        attr = dict(attrs)
        classes = set((attr.get('class') or '').split())
        self.stack.append((tag, classes))
        if tag == 'script':
            self.in_script = True
            self.script_parts = []
            return
        if tag == 'span' and 'sname' in classes and self.msg is None:
            self.span_kind = 'sname'
            self.text_parts = []
            return
        if tag == 'div' and 'msg' in classes:
            self.msg = {
                'message_id': attr.get('msgid') or '',
                'msgtype': (attr.get('msgtype') or '').lower(),
                'classes': classes,
                'sender': '', 'timestamp': '',
            }
            self.msg_depth = len(self.stack)
            self.nt_parts, self.text_parts = [], []
            self.refer_parts, self.card_name, self.file_parts = [], [], []
            return
        if self.msg is None:
            return
        if tag == 'div' and 'nt-box' in classes:
            self.span_kind = 'nt'
        elif tag == 'div' and 'file-box' in classes:
            self.span_kind = 'file'
        elif tag == 'div' and 'card-name' in classes:
            self.span_kind = 'cardname'
        elif tag == 'span' and 'msg-text' in classes:
            self.span_kind = 'refer' if 'refermsg' in classes else 'text'

    def handle_endtag(self, tag):
        if tag in self.VOID_TAGS:
            return
        if tag == 'script':
            self.in_script = False
            joined = ''.join(self.script_parts)
            if (re.search(r'moreWechatMsgs\s*=\s*\[\s*[^\s\]]', joined)
                    or re.search(r'moreWechatMsgs\s*\.\s*push\s*\(', joined)):
                self.has_async_data = True
            if re.search(r'asyncLoadingType\s*=\s*["\']onscroll["\']', joined):
                self.onscroll_mode = True
            self.async_pages = self.has_async_data and self.onscroll_mode
            return
        while self.stack:
            open_tag, classes = self.stack.pop()
            if self.msg is not None and len(self.stack) < self.msg_depth:
                self.msg['text_parts'] = self.text_parts
                self.msg['refer_parts'] = self.refer_parts
                self.msg['card_name'] = self.card_name
                self.msg['file_parts'] = self.file_parts
                self.messages.append(self.msg)
                self.msg = None
                self.span_kind = None
            if open_tag == tag:
                if self.span_kind == 'nt' and tag == 'div' and 'nt-box' in classes:
                    raw = ' '.join(''.join(self.nt_parts).split())
                    name = re.match(r'(.*)\s+(\d{4}[-/]\d{2}[-/]\d{2}\s.*)$', raw)
                    if name:
                        self.msg['sender'] = name.group(1).strip()
                        self.msg['timestamp'] = name.group(2).strip()
                    else:
                        self.msg['timestamp'] = raw
                    self.span_kind = None
                elif self.span_kind in ('text', 'refer', 'cardname', 'sname') and tag == 'span':
                    if self.span_kind == 'sname':
                        self.session = ''.join(self.text_parts).strip()
                        self.text_parts = []
                    elif self.span_kind == 'text':
                        self.text_parts.append('\n')
                    self.span_kind = None
                elif self.span_kind == 'file' and tag == 'div' and 'file-box' in classes:
                    self.span_kind = None
                break

    def handle_data(self, data):
        if self.in_script:
            self.script_parts.append(data)
            return
        if self.span_kind == 'nt':
            self.nt_parts.append(data)
        elif self.span_kind == 'text':
            self.text_parts.append(data)
        elif self.span_kind == 'refer':
            self.refer_parts.append(data)
        elif self.span_kind == 'cardname':
            self.card_name.append(data)
        elif self.span_kind == 'file':
            self.file_parts.append(data)
        elif self.span_kind == 'sname':
            self.text_parts.append(data)


def wechat_html_record(msg, session, defaults, index, filename):
    classes = msg['classes']
    if 'chat-notice' in classes:
        role, kind = 'system', 'system'
    elif 'right' in classes:
        role, kind = 'self', WECHAT_HTML_KINDS.get(msg['msgtype'], 'other')
    elif 'left' in classes:
        role, kind = 'other', WECHAT_HTML_KINDS.get(msg['msgtype'], 'other')
    else:
        role, kind = 'unknown', WECHAT_HTML_KINDS.get(msg['msgtype'], 'other')
    if msg['msgtype'] == '49':
        kind = 'text' if msg['text_parts'] else 'card'
        if msg['file_parts']:
            kind = 'file'
    text = ''.join(msg['text_parts']).strip()
    if kind == 'file' and msg['file_parts']:
        text = ' '.join(''.join(msg['file_parts']).split())
    if kind == 'card' and msg['card_name'] and not text:
        text = ''.join(msg['card_name']).strip()
    if msg['refer_parts']:
        quoted = ' '.join(''.join(msg['refer_parts']).split())
        text = f'{quoted}\n{text}'.strip()
    status = ''
    if re.search(r'撤回了一条消息|recalled a message', text, re.IGNORECASE):
        kind, status = 'recalled', 'recalled'
    return {
        'message_id': clean_cell(msg['message_id']),
        'platform': defaults.get('platform', '微信'),
        'identity': defaults.get('identity', '本人导出'),
        'conversation': clean_cell(defaults.get('conversation') or session),
        'timestamp': clean_cell(msg['timestamp']),
        'sender_role': role,
        'sender': clean_cell(msg['sender'] or ('本人' if role == 'self' else '')),
        'kind': kind,
        'text': clean_cell(text),
        'status': status,
        '_line': f'{filename}#msg{index}',
    }


def from_wechat_html(path, defaults):
    parser = WechatHtmlParser()
    parser.feed(read_text(path))
    parser.close()
    if not parser.messages:
        raise Rejected(f'{path} 未找到 WechatExporter 消息块（div class="msg"）。'
                       '请确认是 WechatExporter 的 HTML 导出且关闭了页内异步加载。')
    rows = []
    for index, msg in enumerate(parser.messages, 1):
        if len(rows) >= MAX_ROWS:
            raise Rejected(f'{path} 超过 {MAX_ROWS} 行，请按会话分批导出。')
        rows.append(wechat_html_record(msg, parser.session, defaults, index, path.name))
    if parser.async_pages:
        rows.append({'_warning': f'{path.name} 检测到页内异步加载消息数组，'
                                 '本工具只解析已渲染的消息块；请在导出时关闭分页，覆盖只能登记部分。'})
    return rows


def load_inputs(paths, fmt, defaults, self_ids):
    rows = []
    for path in paths:
        if fmt == 'feishu-json':
            rows.extend(from_feishu_json(path, defaults, self_ids))
        elif fmt == 'wechat-html':
            rows.extend(from_wechat_html(path, defaults))
        else:
            rows.extend(from_canonical_csv(path, defaults))
    return rows


def fingerprint(record):
    parts = [record.get(name, '') for name in
             ('platform', 'identity', 'conversation', 'timestamp', 'sender_role', 'sender', 'kind', 'text')]
    return hashlib.sha256('\x1f'.join(parts).encode()).hexdigest()


def reconcile(rows, tz_name):
    warnings = [record['_warning'] for record in rows if '_warning' in record]
    rows = [record for record in rows if '_warning' not in record]
    kept, seen_ids, seen_prints = [], {}, {}
    stats = {'input_rows': len(rows), 'duplicates': 0, 'id_conflicts': 0,
             'invalid_time': 0, 'no_conversation': 0}
    problems = list(warnings)
    months = {}
    undated = []
    for record in rows:
        when = parse_timestamp(record.get('timestamp', ''), tz_name)
        if when is None:
            stats['invalid_time'] += 1
            if record.get('kind') == 'system' or record.get('sender_role') == 'system':
                problems.append(f"{record['_line']} 系统消息无时间戳，保留正文待核，不计入月度统计")
                undated.append(record)
                continue
            else:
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
    ordered.extend(undated)
    return ordered, stats, problems, months


def build_metrics(ordered, months, coverage_by_month, source_label, evidence_prefix):
    lines = ['期间|来源|指标|数值|单位|覆盖|依据']
    role_counts = {}
    for record in ordered:
        if '_month' not in record:
            continue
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
        if record['sender_role'] == 'self' and '_month' in record:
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
    parser.add_argument('--format', choices=('csv', 'feishu-json', 'wechat-html'), default='csv',
                        help='csv=统一消息表；feishu-json=飞书接口返回；wechat-html=WechatExporter HTML 导出')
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
                             record['_when'].isoformat(timespec='seconds') if '_when' in record else '',
                             record['sender_role'],
                             record.get('sender', ''), record['kind'], record.get('text', ''),
                             record.get('status', ''), record['_line']])

    reconciliation = {
        'inputs': [str(path) for path in options.input],
        'format': options.format, 'timezone': options.tz,
        'source': source_label, 'identity': identity_label,
        'coverage_by_month': {month: coverage_by_month.get(month, '部分') for month in sorted(months)},
        'totals': {**stats, 'kept_rows': len(ordered),
                   'undated_system': sum(1 for record in ordered if '_when' not in record)},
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
