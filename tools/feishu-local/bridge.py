import json
import re
import subprocess
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft7Validator


ROOT = Path(__file__).resolve().parent
HOME = Path.home()
CLI = HOME / '.local/lib/node_modules/@larksuite/cli/bin/lark-cli'
VERSION = 'lark-cli version 1.0.96'
SERVER = 'feishu-local'
EMPTY = '/var/empty'
MAX_OUTPUT = 4 * 1024 * 1024
EXEC_TIMEOUT = 60
STATUS_TIMEOUT = 20
DOMAINS = {
    'application': '应用', 'approval': '审批', 'apps': '应用开发', 'attendance': '考勤',
    'base': '多维表格 记录 仪表盘', 'calendar': '日历 日程 会议', 'contact': '通讯录 联系人',
    'docs': '文档 云文档', 'drive': '云盘 云空间 文件 权限', 'event': '订阅 事件',
    'im': '聊天 消息 群聊 单聊 即时通讯', 'mail': '邮件 邮箱', 'markdown': '文档',
    'mindnotes': '思维笔记 脑图', 'minutes': '妙记', 'note': '会议纪要', 'okr': '目标',
    'sheets': '电子表格 单元格', 'slides': '演示文稿', 'task': '任务 待办', 'vc': '会议',
    'whiteboard': '白板', 'wiki': '知识库 空间',
}
SHORTCUTS = {
    'im +chat-list': 'types sort page-size page-token user-id-type exclude-muted',
    'im +chat-search': 'query chat-modes member-ids page-size page-token sort search-types',
    'im +chat-members-list': 'chat-id member-id-type member-types page-size page-token',
    'im +chat-messages-list': 'chat-id user-id start end order page-size page-token no-reactions',
    'im +messages-search': 'query chat-id chat-type sender sender-type start end page-token page-size no-reactions is-at-me',
    'im +messages-mget': 'message-ids no-reactions',
    'im +threads-messages-list': 'thread order page-size page-token no-reactions',
    'im +messages-send': 'chat-id user-id text idempotency-key',
    'im +messages-reply': 'message-id text reply-in-thread idempotency-key',
    'im +messages-edit': 'message-id text',
    'im +chat-create': 'name description chat-mode type owner users bots',
    'im +chat-update': 'chat-id name description',
    'calendar +agenda': 'calendar-id start end',
    'calendar +create': 'calendar-id summary start end description attendee-ids',
    'docs +search': 'query filter page-size page-token',
    'docs +fetch': 'doc detail doc-format scope keyword max-depth start-block-id end-block-id revision-id',
    'docs +history-list': 'doc page-size page-token',
    'base +base-get': 'base-token', 'base +table-list': 'base-token',
    'base +field-list': 'base-token table-id', 'base +view-list': 'base-token table-id limit offset',
    'base +record-list': 'base-token table-id field-id view-id filter-json sort-json offset limit',
    'base +record-get': 'base-token table-id record-id field-id',
    'base +record-upsert': 'base-token table-id record-id json',
    'task +get-my-tasks': 'query due-start due-end page-token',
    'task +get-related-tasks': 'created-by-me followed-by-me include-complete page-token',
    'task +search': 'query assignee creator follower page-token',
    'task +comment': 'task-id content', 'task +complete': 'task-id', 'task +reopen': 'task-id',
    'task +create': 'summary description assignee follower due tasklist-id idempotency-key',
    'contact +get-user': 'user-id user-id-type', 'contact +search-user': 'query page-size user-ids',
    'contact +search-bot': 'query page-size chat-ids',
    'drive +search': 'query doc-types creator-ids folder-tokens space-ids page-size page-token',
    'drive +create-folder': 'name folder-token',
    'sheets +cells-get': 'spreadsheet-token sheet-id sheet-name range max-chars',
    'sheets +workbook-info': 'spreadsheet-token',
    'wiki +node-get': 'node-token space-id', 'mail +triage': 'query folder-id mailbox max page-token',
}
ALIASES = {
    'im +messages-send': '发消息 发送消息 群发言 私聊 发送文本',
    'im +messages-search': '搜索消息 消息搜索 查消息 搜聊天记录 历史消息 全年消息',
    'im +chat-messages-list': '查询群消息 聊天记录 群历史消息 会话历史',
    'im +chat-list': '我的群 会话列表 群列表', 'im +chat-search': '找群 搜群 搜索会话',
    'im +messages-reply': '回复消息', 'im +messages-edit': '编辑消息 修改消息',
    'im +chat-members-list': '群成员 群人员', 'im +chat-create': '创建群 建群 拉群',
    'task +create': '创建任务 新建任务 创建待办', 'task +search': '搜索任务 搜索待办',
    'task +get-my-tasks': '我的任务 我的待办', 'task +complete': '完成任务',
    'calendar +agenda': '日程表 查日程 查日历 今日日程 会议安排',
    'calendar +create': '创建日程 新建日程 安排会议 约会', 'docs +fetch': '读取文档 获取文档 文档内容',
    'docs +search': '搜索文档 文档搜索', 'drive +search': '搜索文档 搜索文件',
    'base +record-list': '读取多维表格 查询记录', 'base +record-upsert': '新增记录 更新记录 写入多维表格',
    'contact +search-user': '查人 找人 搜索联系人', 'wiki +node-get': '知识库节点',
    'sheets +cells-get': '读取电子表格 读取单元格', 'mail +triage': '查邮件 未读邮件',
}
REQUIRED = {
    'im +messages-send': 'text', 'im +messages-reply': 'message-id text',
    'im +messages-edit': 'message-id text', 'im +messages-mget': 'message-ids',
    'im +chat-members-list': 'chat-id', 'im +chat-update': 'chat-id',
    'im +threads-messages-list': 'thread', 'calendar +create': 'summary start end',
    'docs +fetch': 'doc', 'docs +history-list': 'doc', 'task +create': 'summary',
    'task +comment': 'task-id content', 'task +complete': 'task-id', 'task +reopen': 'task-id',
    'drive +create-folder': 'name', 'base +base-get': 'base-token', 'base +table-list': 'base-token',
    'base +field-list': 'base-token table-id', 'base +view-list': 'base-token table-id',
    'base +record-list': 'base-token table-id', 'base +record-get': 'base-token table-id record-id',
    'base +record-upsert': 'base-token table-id json', 'wiki +node-get': 'node-token',
    'sheets +cells-get': 'spreadsheet-token', 'sheets +workbook-info': 'spreadsheet-token',
}
TEXT = {'type': 'string'}
BLOCKED = {'mail user_mailbox.message.attachments download_url',
           'mail user_mailbox.template.attachments download_url',
           'task agent register_agent', 'task agent update_agent_profile'}
SECRET = re.compile(r'^(?:(?:app|client|api|access)?[_-]?secret|(?:app|user|tenant)?[_-]?access[_-]?token|refresh[_-]?token|authorization|cookie|password|device[_-]?code|private[_-]?key|api[_-]?key|secret[_-]?key|id[_-]?token)$', re.I)
SENSITIVE_TEXT = re.compile(
    r'(?i)\b((?:(?:app|client|tenant|user|bot|access|refresh)[-_ ]?)*'
    r'(?:secret|access[-_ ]?token|refresh[-_ ]?token|id[-_ ]?token)'
    r'|authorization|cookie|password|api[-_ ]?key|secret[-_ ]?key)\b'
    r'(\s*[:=]\s*(?:(?:Bearer|Basic|Token)\s+)?)([^\s,;]+)')


class Rejected(Exception):
    pass


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def environment(offline=False):
    return {'HOME': EMPTY if offline else str(HOME), 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin',
            'LANG': 'en_US.UTF-8', 'TZ': 'Asia/Shanghai', 'LARKSUITE_CLI_NO_UPDATE_NOTIFIER': '1',
            'LARKSUITE_CLI_NO_SKILLS_NOTIFIER': '1'}


def process(command, *, offline=False, stdin=b'', timeout=15):
    try:
        return subprocess.run(command, input=stdin, capture_output=True, timeout=timeout,
                              cwd=EMPTY, env=environment(offline))
    except (OSError, subprocess.SubprocessError):
        raise Rejected('子进程不可用或超时。写入结果未知时请先核对，不要自动重试。') from None


def static(*args):
    result = process([CLI, *args], offline=True)
    if result.returncode:
        raise Rejected('无法读取 CLI 离线目录，请检查安装和版本。')
    return result.stdout.decode()


def schema_object(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}


def simplify(spec):
    result = {key: spec[key] for key in ('type', 'description', 'required', 'enum', 'minimum', 'maximum',
              'maxLength', 'minLength', 'minItems', 'maxItems') if key in spec}
    if 'properties' in spec:
        result['properties'] = {key: simplify(value) for key, value in spec['properties'].items() if key != 'yes'}
        result['additionalProperties'] = False
    if 'items' in spec:
        result['items'] = simplify(spec['items'])
    return result


@lru_cache(maxsize=1)
def catalog():
    if static('--version').strip() != VERSION:
        raise Rejected('CLI 版本变更，需先重新核验接口和风险。')
    entries = {}
    for item in json.loads(static('schema')):
        name, meta = item['name'], item['_meta']
        if not re.fullmatch(r'[a-z_]+ [a-z_.]+ [a-z_][a-z0-9_]*', name) or name.split()[0] not in DOMAINS:
            raise Rejected('发现未知 CLI 命令格式。')
        schema = item['inputSchema']
        allowed = (name not in BLOCKED and not (set(schema['properties']) - {'params', 'data', 'yes'})
                   and meta.get('risk') in ('read', 'write', 'high-risk-write'))
        entries[name] = {'name': name, 'description': item.get('description') or name, 'enabled': allowed,
                         'risk': meta.get('risk'), 'identities': meta['access_tokens'],
                         'scopes': meta.get('scopes', []), 'required_scopes': meta.get('required_scopes', []),
                         'docs': meta.get('doc_url'), 'input': simplify(schema)}
    for name in SHORTCUTS:
        entries[name] = {'name': name, 'enabled': True, 'description': DOMAINS[name.split()[0]]}
    return entries


@lru_cache(maxsize=32)
def extra_shortcuts(domain):
    if domain not in DOMAINS:
        raise Rejected('未知业务域。')
    commands = re.findall(r'^  (\+[a-z0-9_-]+) +(.+)$', static(domain, '--help'), re.M)
    return [{'name': f'{domain} {key}', 'description': desc, 'enabled': False}
            for key, desc in commands if f'{domain} {key}' not in SHORTCUTS]


@lru_cache(maxsize=64)
def describe(name):
    entry = catalog().get(name)
    if not entry:
        raise Rejected('该操作未开放。先用 feishu_find 查询可用名称。')
    if name not in SHORTCUTS:
        return entry
    help_text = static(*name.split(), '--help')
    risk = re.search(r'^Risk: (read|write|high-risk-write)$', help_text, re.M)
    identity = re.search(r'--as +string +identity type: ((?:user|bot)(?: \| (?:user|bot))?)', help_text)
    if not risk or not identity:
        raise Rejected('快捷命令缺少身份或风险标记。')
    properties = {}
    for flag in SHORTCUTS[name].split():
        found = re.search(r'^ +--' + re.escape(flag) + r' +(.+)$', help_text, re.M)
        if not found:
            raise Rejected('快捷命令参数已变更。')
        spec = {'type': 'string', 'description': found.group(1).strip()[:260]}
        if flag in ('exclude-muted', 'no-reactions', 'is-at-me', 'reply-in-thread', 'created-by-me',
                    'followed-by-me', 'include-complete'):
            spec['type'] = 'boolean'
        elif flag in ('page-size', 'max', 'offset', 'limit', 'max-chars', 'max-depth', 'revision-id'):
            spec['type'] = 'integer'
            if flag in ('page-size', 'max', 'limit'):
                spec.update(minimum=1, maximum=50)
        elif flag == 'field-id':
            spec.update(type='array', items=TEXT, maxItems=50)
        elif flag in ('json', 'filter-json', 'filter'):
            spec['type'] = 'object'
        elif flag == 'sort-json':
            spec['type'] = 'array'
        properties[flag] = spec
    required = REQUIRED.get(name, '').split()
    for key in required:
        if properties[key]['type'] == 'string':
            properties[key]['minLength'] = 1
    spec = schema_object(properties, required)
    if name in ('im +messages-send', 'im +chat-messages-list'):
        spec['oneOf'] = [{'required': ['chat-id']}, {'required': ['user-id']}]
    return {**entry, 'risk': risk[1], 'identities': identity[1].split(' | '),
            'input': spec, 'description': help_text.splitlines()[0],
            'scopes': None, 'has_format': '--format ' in help_text}


def find(query='', domain='', offset=0, limit=20, include_unavailable=False):
    entries = catalog()
    if domain and domain not in DOMAINS:
        raise Rejected('未知业务域。')
    if not query and not domain:
        return {'domains': DOMAINS, 'standard': len(entries) - len(SHORTCUTS),
                'prepared': sum(item['enabled'] for item in entries.values()),
                'shortcut_count': len(SHORTCUTS), 'note': '静态目录不是实授权限。指定 domain 或 query 查看操作。'}
    if include_unavailable and not domain:
        raise Rejected('需指定 domain 才能列出未适配的快捷命令。')
    items = list(entries.values()) + (extra_shortcuts(domain) if include_unavailable else [])
    hits = []
    for item in items:
        name = item['name']
        group = name.split()[0]
        if (domain and group != domain) or (not include_unavailable and not item['enabled']):
            continue
        text = f"{name} {DOMAINS[group]} {item['description']} {ALIASES.get(name, '')}".lower()
        if not all(word in text for word in query.lower().split()):
            continue
        hits.append(item)
    hits.sort(key=lambda item: (not item['enabled'], query not in ALIASES.get(item['name'], ''),
                                item['name'] not in SHORTCUTS, item['name']))
    page = []
    for item in hits[offset:offset + limit]:
        entry = describe(item['name']) if item['enabled'] else item
        page.append({key: value[:160] if isinstance(value, str) else value for key, value in entry.items()
                     if key in ('name', 'enabled', 'risk', 'identities', 'description')})
    return {'total': len(hits), 'items': page, 'next_offset': offset + limit if offset + limit < len(hits) else None}


def check_input(value):
    if isinstance(value, dict):
        for key, child in value.items():
            check_input(key)
            if SECRET.fullmatch(key) or key.lower() in ('yes', 'confirmed', 'app-secret-stdin'):
                raise Rejected('不得传入认证信息或代替本人确认。')
            check_input(child)
    elif isinstance(value, list):
        for child in value:
            check_input(child)
    elif isinstance(value, str):
        if value.strip().startswith('@') or value.strip() == '-' or '\x00' in value:
            raise Rejected('不接受文件引用、标准输入标记或 NUL。')
        if re.search(r'[\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]', value):
            raise Rejected('参数含不可见方向控制符。')


def prepare(operation, identity, inputs):
    entry = describe(operation)
    if not entry['enabled'] or identity not in entry['identities']:
        raise Rejected('当前操作未开放或不支持该身份；不会切换身份。')
    if len(encode(inputs).encode()) > 32000:
        raise Rejected('请求过长，请缩小范围。')
    check_input(inputs)
    if not Draft7Validator(entry['input']).is_valid(inputs):
        raise Rejected('参数与接口定义不符，请用 feishu_describe 核对字段、类型及必填项。')
    args = [*operation.split(), '--as', identity]
    stdin = b''
    if operation in SHORTCUTS:
        if any(isinstance(inputs[key], str) and not inputs[key].strip() for key in entry['input']['required']):
            raise Rejected('必填参数不能为空。')
        if operation in ('im +messages-send', 'im +chat-messages-list'):
            if bool(inputs.get('user-id')) == bool(inputs.get('chat-id')):
                raise Rejected('请仅指定一个 chat-id 或 user-id。')
        if identity == 'bot' and ((operation == 'im +chat-list' and ('p2p' in inputs.get('types', '') or inputs.get('exclude-muted')))
                                  or (operation == 'im +chat-messages-list' and 'user-id' in inputs)):
            raise Rejected('个人会话或个人设置需要显式 user 身份。')
        if 'doc' in inputs and not re.fullmatch(r'[A-Za-z0-9_-]+', inputs['doc']):
            raise Rejected('请只传文档标识，不传链接。')
        if entry['has_format']:
            args.append('--format=json')
        for key, value in inputs.items():
            values = value if key == 'field-id' else [value]
            for part in values:
                arg = part if isinstance(part, str) else encode(part)
                args.append(f'--{key}={arg}')
    else:
        for key in ('params', 'data'):
            if key not in inputs:
                continue
            if key == 'params' and 'data' in inputs:
                args.append('--params=' + encode(inputs[key]))
            else:
                args.append(f'--{key}=-')
                stdin = encode(inputs[key]).encode()
    return entry, args, stdin


def decode_payload(raw):
    if not raw:
        return None
    if len(raw) > MAX_OUTPUT:
        raise Rejected('CLI 返回内容过大，请缩小范围或分页。')
    try:
        return json.loads(raw.decode())
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def redact(value):
    if isinstance(value, dict):
        return {key: '[REDACTED]' if SECRET.fullmatch(str(key)) else redact(child)
                for key, child in value.items() if key != 'yes'}
    if isinstance(value, list):
        return [redact(child) for child in value]
    if isinstance(value, str):
        return SENSITIVE_TEXT.sub(lambda match: match.group(1) + match.group(2) + '[REDACTED]', value)
    return value


def cli_error(payload, returncode):
    error = payload.get('error') if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        error = {'type': 'cli', 'message': 'CLI 执行失败；未输出可解析的错误详情。'}
    allowed = ('type', 'subtype', 'code', 'message', 'hint', 'missing_scopes', 'risk', 'action')
    return {key: redact(error[key]) for key in allowed if key in error} | {'exit_code': returncode}


def invoke(operation, identity, inputs, *, confirmed=False, timeout=EXEC_TIMEOUT):
    entry, args, stdin = prepare(operation, identity, inputs)
    if confirmed and entry['risk'] == 'high-risk-write':
        args.append('--yes')
    result = process([CLI, *args], stdin=stdin, timeout=timeout)
    stdout_payload = decode_payload(result.stdout)
    stderr_payload = decode_payload(result.stderr)
    payload = stdout_payload if isinstance(stdout_payload, dict) else stderr_payload
    base = {'operation': operation, 'identity': identity, 'risk': entry['risk']}
    if result.returncode == 0 and isinstance(stdout_payload, dict) and stdout_payload.get('ok') is True:
        response = {'ok': True, **base}
        if 'data' in stdout_payload:
            response['data'] = redact(stdout_payload['data'])
        if 'meta' in stdout_payload:
            response['meta'] = redact(stdout_payload['meta'])
        return response
    error = cli_error(payload, result.returncode)
    confirmation = (result.returncode == 10 or error.get('subtype') == 'confirmation_required')
    return {'ok': False, **base, 'confirmation_required': confirmation, 'error': error}


def auth_status(include_scopes=False):
    result = process([CLI, 'auth', 'status', '--json'], timeout=STATUS_TIMEOUT)
    payload = decode_payload(result.stdout) or decode_payload(result.stderr)
    if result.returncode or not isinstance(payload, dict):
        raise Rejected('无法读取本机飞书认证状态；请先在本机终端运行 lark-cli auth status。')
    source = payload.get('data') if isinstance(payload.get('data'), dict) else payload
    identities = source.get('identities') or {}
    safe_identities = {}
    for name in ('bot', 'user'):
        item = identities.get(name) or {}
        selected = {key: item[key] for key in ('status', 'available', 'message',
                                               'expiresAt', 'refreshExpiresAt')
                    if key in item and key not in ('tokenStatus',)}
        if isinstance(item.get('scope'), str):
            selected['scope_count'] = len(item['scope'].split())
        safe_identities[name] = selected
    status = {
        'appId': source.get('appId'), 'brand': source.get('brand'),
        'default_identity': source.get('defaultAs') or source.get('identity'),
        'identities': safe_identities,
        'scope_visibility': 'CLI 仅显示 user 授权 scope；bot 实际授权以调用时的 missing_scopes 为准。',
    }
    if include_scopes:
        scopes = process([CLI, 'auth', 'scopes', '--format', 'json'], timeout=STATUS_TIMEOUT)
        scope_payload = decode_payload(scopes.stdout) or decode_payload(scopes.stderr)
        if scopes.returncode or not isinstance(scope_payload, dict):
            status['scopes_error'] = '无法读取 app scopes；不影响已登录身份的调用。'
        else:
            status['user_scopes'] = scope_payload.get('userScopes') or []
            status['user_scope_count'] = scope_payload.get('count', len(status['user_scopes']))
    entries = catalog()
    status['catalog'] = {
        'operations': len(entries),
        'prepared': sum(item['enabled'] for item in entries.values()),
        'shortcuts': len(SHORTCUTS),
        'notice': '目录只表示接口已适配，不表示机器人已获授权或目标资源可见。',
    }
    return status
