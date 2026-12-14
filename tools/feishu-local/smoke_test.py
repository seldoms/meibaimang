"""离线验收：MCP 握手、目录、只读调用、写入审批和输出脱敏。"""

import asyncio
import json
import os
import pty
import shutil
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import approvals


HERE = Path(__file__).resolve().parent
SERVER = HERE / 'server.py'
SCHEMA = [
    {'name': 'contact users get', 'description': 'test-read unique-contact',
     '_meta': {'risk': 'read', 'access_tokens': ['bot', 'user'],
               'scopes': ['contact:contact.base:readonly'], 'required_scopes': []},
     'inputSchema': {'type': 'object', 'properties': {'params': {'type': 'object'},
                                                       'data': {'type': 'object'}}}},
    {'name': 'im messages send', 'description': 'test-write unique-message',
     '_meta': {'risk': 'write', 'access_tokens': ['bot', 'user'],
               'scopes': ['im:message'], 'required_scopes': []},
     'inputSchema': {'type': 'object', 'properties': {'params': {'type': 'object'},
                                                       'data': {'type': 'object'}}}},
    {'name': 'drive files delete', 'description': 'test-high unique-delete',
     '_meta': {'risk': 'high-risk-write', 'access_tokens': ['bot', 'user'],
               'scopes': ['drive:drive'], 'required_scopes': []},
     'inputSchema': {'type': 'object', 'properties': {'params': {'type': 'object'},
                                                       'data': {'type': 'object'}}}},
]

FAKE = r'''#!{python}
import json
import sys
from pathlib import Path

TRACE = Path({trace!r})


def record(args, stdin):
    with TRACE.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({{'args': args, 'stdin': stdin.decode('utf-8', 'replace')}},
                                ensure_ascii=False) + '\n')


def main():
    args = sys.argv[1:]
    if args == ['--version']:
        print('lark-cli version 1.0.96')
        return 0
    if args == ['schema']:
        print(json.dumps({schema!r}, ensure_ascii=False))
        return 0
    if args[:2] == ['auth', 'status']:
        print(json.dumps({{
            'appId': 'cli_test', 'brand': 'feishu', 'defaultAs': 'auto', 'identity': 'bot',
            'identities': {{
                'bot': {{'status': 'ready', 'available': True,
                         'message': 'Bot identity: ready', 'scope': 'im:message:readonly'}},
                'user': {{'status': 'ready', 'available': True,
                          'message': 'User identity: ready', 'userName': '测试用户',
                          'openId': 'ou_test', 'tokenStatus': 'valid',
                          'scope': 'im:message:readonly task:task:read'}},
            }},
        }}, ensure_ascii=False))
        return 0
    if args[:2] == ['auth', 'scopes']:
        print(json.dumps({{'appId': 'cli_test', 'brand': 'feishu', 'count': 2,
                           'tokenType': 'user',
                           'userScopes': ['im:message:readonly', 'task:task:read']}},
                         ensure_ascii=False))
        return 0
    if not args or args[0] == '+':
        return 1
    stdin = sys.stdin.buffer.read()
    record(args, stdin)
    identity = args[args.index('--as') + 1] if '--as' in args else 'bot'
    operation = ' '.join(args[:3])
    if operation == 'contact users get':
        try:
            request = json.loads(stdin) if stdin else {{}}
        except json.JSONDecodeError:
            request = {{}}
        if isinstance(request, dict) and request.get('fail'):
            print(json.dumps({{
                'ok': False, 'identity': identity,
                'error': {{'type': 'validation', 'subtype': 'invalid_params',
                           'message': 'bad app_secret=LEAK2', 'action': operation}},
            }}, ensure_ascii=False), file=sys.stderr)
            return 10
        print(json.dumps({{
            'ok': True, 'identity': identity,
            'data': {{'user': {{'id': 'u1'}}, 'app_secret': 'LEAK', 'page_token': 'keep',
                      'access_token': 'LEAK2',
                      'nested': {{'client_secret': 'LEAK3', 'refreshToken': 'LEAK4',
                                  'password': 'LEAK5'}},
                      'message': 'authorization=Bearer LEAK6'}},
            'meta': {{'count': 1}}, '_notice': {{'update': 'ignore'}},
        }}, ensure_ascii=False))
        return 0
    if operation == 'drive files delete' and '--yes' not in args:
        print(json.dumps({{
            'ok': False, 'identity': identity,
            'error': {{'type': 'confirmation', 'subtype': 'confirmation_required',
                       'message': 'needs confirmation', 'hint': 'add --yes',
                       'risk': 'high-risk-write', 'action': operation}},
        }}, ensure_ascii=False), file=sys.stderr)
        return 10
    print(json.dumps({{'ok': True, 'identity': identity,
                       'data': {{'done': operation, 'confirmed': '--yes' in args}}}},
                     ensure_ascii=False))
    return 0


raise SystemExit(main())
'''


@asynccontextmanager
async def connect(server: Path, state: Path, *extra_args: str):
    options = StdioServerParameters(command=sys.executable,
                                    args=['-I', '-B', str(server), '--state', str(state),
                                          *extra_args])
    async with stdio_client(options) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            yield session


async def call(session, name: str, **arguments) -> dict:
    result = await session.call_tool(name, arguments)
    assert result.structuredContent is not None, name
    assert json.loads(result.content[0].text) == result.structuredContent
    return result.structuredContent


def run_approve(server: Path, state: Path, request_id: str, phrase: str, *, tty: bool):
    command = [sys.executable, '-I', '-B', str(server), '--state', str(state),
               'approve', request_id]
    if not tty:
        return subprocess.run(command, input=phrase + '\n', text=True,
                              capture_output=True, check=False)
    master, slave = pty.openpty()
    try:
        result = subprocess.Popen(command, stdin=slave, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        os.close(slave)
        slave = -1
        try:
            os.write(master, (phrase + '\n').encode())
        except OSError:
            pass
        stdout, stderr = result.communicate(timeout=10)
        return subprocess.CompletedProcess(command, result.returncode, stdout, stderr)
    finally:
        if slave >= 0:
            os.close(slave)
        os.close(master)


def trace(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]


async def check_mcp(server: Path, state: Path, trace_path: Path) -> None:
    async with connect(server, state) as session:
        tools = (await session.list_tools()).tools
        assert {tool.name for tool in tools} == {
            'feishu_status', 'feishu_find', 'feishu_describe', 'feishu_read',
            'feishu_prepare_write', 'feishu_apply_write', 'feishu_pending_writes',
        }
        by_name = {tool.name: tool for tool in tools}
        assert by_name['feishu_read'].inputSchema['properties']['identity']['enum'] == ['bot']
        assert by_name['feishu_prepare_write'].inputSchema['properties']['identity']['enum'] == ['bot']
        status = await call(session, 'feishu_status', include_scopes=True)
        assert status['user_identity_enabled'] is False
        assert status['identities']['bot']['status'] == 'ready'
        assert status['user_scope_count'] == 2
        assert 'openId' not in status['identities']['user']
        assert 'userName' not in status['identities']['user']
        assert status['catalog'] == {'operations': 43, 'prepared': 43, 'shortcuts': 40,
                                     'notice': '目录只表示接口已适配，不表示机器人已获授权或目标资源可见。'}
        summary = await call(session, 'feishu_find')
        assert summary['standard'] == 3 and summary['shortcut_count'] == 40

        found = await call(session, 'feishu_find', query='unique-contact')
        assert found['total'] == 1 and found['items'][0]['name'] == 'contact users get'
        described = await call(session, 'feishu_describe', operation='im messages send')
        assert described['operation']['risk'] == 'write'

        before = len(trace(trace_path))
        user_denied = await session.call_tool('feishu_read', {
            'operation': 'contact users get', 'identity': 'user',
            'inputs': {'params': {'user_id': 'u1'}},
        })
        assert user_denied.isError
        user_prepare_denied = await session.call_tool('feishu_prepare_write', {
            'operation': 'im messages send', 'identity': 'user',
            'inputs': {'data': {'text': 'x'}},
        })
        assert user_prepare_denied.isError
        assert len(trace(trace_path)) == before

        read = await call(session, 'feishu_read', operation='contact users get',
                          identity='bot', inputs={'params': {'user_id': 'u1'}})
        assert read['ok'] is True
        assert read['data']['app_secret'] == '[REDACTED]'
        assert read['data']['page_token'] == 'keep'
        assert read['data']['access_token'] == '[REDACTED]'
        assert read['data']['nested']['client_secret'] == '[REDACTED]'
        assert read['data']['nested']['refreshToken'] == '[REDACTED]'
        assert read['data']['nested']['password'] == '[REDACTED]'
        assert read['data']['message'] == 'authorization=[REDACTED]' or 'LEAK6' not in read['data']['message']
        assert 'LEAK' not in json.dumps(read, ensure_ascii=False)
        assert '_notice' not in read
        failed = await call(session, 'feishu_read', operation='contact users get',
                            inputs={'params': {'fail': True}})
        assert failed['ok'] is False and failed['error']['exit_code'] == 10
        assert failed['error']['subtype'] == 'invalid_params'
        assert 'LEAK2' not in json.dumps(failed, ensure_ascii=False)
        before = len(trace(trace_path))
        denied = await session.call_tool('feishu_read', {
            'operation': 'im messages send', 'inputs': {'data': {'text': 'x'}},
        })
        assert denied.isError
        assert len(trace(trace_path)) == before

        rejected = await call(session, 'feishu_prepare_write', operation='im messages send',
                              inputs={'data': {'text': 'reject me'}})
        reject = subprocess.run(
            [sys.executable, '-I', '-B', str(server), '--state', str(state),
             'reject', rejected['approval_id']],
            text=True, capture_output=True, check=False,
        )
        assert reject.returncode == 0, reject.stderr
        rejected_approve = run_approve(server, state, rejected['approval_id'], 'y', tty=True)
        assert rejected_approve.returncode == 2 and '已被拒绝' in rejected_approve.stderr
        rejected_apply = await session.call_tool('feishu_apply_write',
                                                 {'approval_id': rejected['approval_id']})
        assert rejected_apply.isError
        after_reject = await call(session, 'feishu_pending_writes')
        assert not any(item['id'] == rejected['approval_id'] for item in after_reject['items'])

        prepared = await call(session, 'feishu_prepare_write', operation='im messages send',
                              inputs={'data': {'text': 'hello'}})
        assert prepared['executed'] is False and prepared['risk'] == 'write'
        assert len(trace(trace_path)) == before
        pending = await call(session, 'feishu_pending_writes')
        assert any(item['id'] == prepared['approval_id'] and not item['approved']
                   for item in pending['items'])
        not_approved = await session.call_tool('feishu_apply_write',
                                               {'approval_id': prepared['approval_id']})
        assert not_approved.isError
        piped = run_approve(server, state, prepared['approval_id'], 'y', tty=False)
        assert piped.returncode == 2 and '交互式终端' in piped.stderr
        still_not_approved = await session.call_tool('feishu_apply_write',
                                                     {'approval_id': prepared['approval_id']})
        assert still_not_approved.isError

        approve = run_approve(server, state, prepared['approval_id'], 'y', tty=True)
        assert approve.returncode == 0, approve.stderr
        applied = await call(session, 'feishu_apply_write', approval_id=prepared['approval_id'])
        assert applied['ok'] is True and applied['data']['done'] == 'im messages send'
        assert len(trace(trace_path)) == before + 1
        replay = await session.call_tool('feishu_apply_write', {'approval_id': prepared['approval_id']})
        assert replay.isError

        high = await call(session, 'feishu_prepare_write', operation='drive files delete',
                          inputs={'data': {'file_token': 'f1'}})
        wrong = run_approve(server, state, high['approval_id'], 'y', tty=True)
        assert wrong.returncode == 2
        still_blocked = await session.call_tool('feishu_apply_write', {'approval_id': high['approval_id']})
        assert still_blocked.isError
        approve_high = run_approve(server, state, high['approval_id'], 'APPROVE', tty=True)
        assert approve_high.returncode == 0, approve_high.stderr
        high_applied = await call(session, 'feishu_apply_write', approval_id=high['approval_id'])
        assert high_applied['ok'] is True and high_applied['data']['confirmed'] is True
        assert any(record['args'][-1] == '--yes' for record in trace(trace_path))

        expired = await call(session, 'feishu_prepare_write', operation='im messages send',
                             inputs={'data': {'text': 'expired'}})
        expired_path = state / 'pending' / f"{expired['approval_id']}.json"
        record = json.loads(expired_path.read_text(encoding='utf-8'))
        record['expires_at'] = int(time.time()) - 1
        expired_path.write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
        expired_approve = run_approve(server, state, expired['approval_id'], 'y', tty=True)
        assert expired_approve.returncode == 2 and '已过期' in expired_approve.stderr
        expired_apply = await session.call_tool('feishu_apply_write',
                                                {'approval_id': expired['approval_id']})
        assert expired_apply.isError

        tampered = await call(session, 'feishu_prepare_write', operation='im messages send',
                              inputs={'data': {'text': 'original'}})
        tampered_path = state / 'pending' / f"{tampered['approval_id']}.json"
        record = json.loads(tampered_path.read_text(encoding='utf-8'))
        record['inputs']['data']['text'] = 'tampered'
        tampered_path.write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
        tampered_approve = run_approve(server, state, tampered['approval_id'], 'y', tty=True)
        assert tampered_approve.returncode == 2 and '损坏' in tampered_approve.stderr

        bad_id = await session.call_tool('feishu_apply_write', {'approval_id': '../../etc/passwd'})
        assert bad_id.isError
        bad_yes = await session.call_tool('feishu_read', {
            'operation': 'contact users get', 'inputs': {'params': {'yes': True}},
        })
        assert bad_yes.isError
        print('MCP 离线验收通过：7 个工具、目录、只读、两次人工批准、重放拦截、脱敏')


async def check_allow_user(server: Path, state: Path, trace_path: Path) -> str:
    async with connect(server, state, '--allow-user') as session:
        tools = (await session.list_tools()).tools
        by_name = {tool.name: tool for tool in tools}
        assert by_name['feishu_read'].inputSchema['properties']['identity']['enum'] == ['bot', 'user']
        assert by_name['feishu_prepare_write'].inputSchema['properties']['identity']['enum'] == ['bot', 'user']
        status = await call(session, 'feishu_status')
        assert status['user_identity_enabled'] is True
        before = len(trace(trace_path))
        read = await call(session, 'feishu_read', operation='contact users get',
                          identity='user', inputs={'params': {'user_id': 'u1'}})
        assert read['ok'] is True and read['identity'] == 'user'
        assert len(trace(trace_path)) == before + 1
        prepared = await call(session, 'feishu_prepare_write', operation='im messages send',
                              identity='user', inputs={'data': {'text': 'user gate'}})
        assert prepared['identity'] == 'user' and prepared['executed'] is False
        assert len(trace(trace_path)) == before + 1
        pending = await call(session, 'feishu_pending_writes')
        assert any(item['id'] == prepared['approval_id'] for item in pending['items'])
        print('--allow-user 门禁验收通过：默认关闭、显式开启、user 只读可调用')
        return prepared['approval_id']


async def check_default_user_isolation(server: Path, state: Path, trace_path: Path,
                                       approval_id: str) -> None:
    async with connect(server, state) as session:
        pending = await call(session, 'feishu_pending_writes')
        assert not any(item['id'] == approval_id for item in pending['items'])
        before = len(trace(trace_path))
        denied = await session.call_tool('feishu_apply_write', {'approval_id': approval_id})
        assert denied.isError
        assert len(trace(trace_path)) == before
    async with connect(server, state, '--allow-user') as session:
        pending = await call(session, 'feishu_pending_writes')
        assert any(item['id'] == approval_id for item in pending['items'])
    print('默认实例隔离验收通过：个人写请求不可见、不可执行、未被消费')


def check_approval_permissions() -> None:
    with TemporaryDirectory(dir=HERE) as folder:
        root = Path(folder) / 'state'
        store = approvals.Store(root)
        pending = root / 'pending'
        os.chmod(pending, 0o500)
        try:
            store.create('im messages send', 'bot', 'write', {'data': {'text': 'x'}})
            raise AssertionError('expected ApprovalError')
        except approvals.ApprovalError:
            pass
        finally:
            os.chmod(pending, 0o700)
    print('批准目录权限验收通过：不可写时受控失败')


async def main() -> None:
    with TemporaryDirectory(dir=HERE) as folder:
        root = Path(folder)
        trace_path = root / 'trace.jsonl'
        fake = root / 'fake-lark-cli'
        fake.write_text(FAKE.format(python=sys.executable, trace=str(trace_path), schema=SCHEMA),
                        encoding='utf-8')
        fake.chmod(0o755)
        copy = root / 'server'
        copy.mkdir()
        for name in ('bridge.py', 'approvals.py', 'server.py'):
            shutil.copyfile(HERE / name, copy / name)
        source = (copy / 'bridge.py').read_text(encoding='utf-8')
        old = "CLI = HOME / '.local/lib/node_modules/@larksuite/cli/bin/lark-cli'"
        assert old in source
        (copy / 'bridge.py').write_text(source.replace(old, f'CLI = Path({str(fake)!r})'),
                                        encoding='utf-8')
        await check_mcp(copy / 'server.py', root / 'state', trace_path)
        user_approval = await check_allow_user(copy / 'server.py', root / 'state', trace_path)
        await check_default_user_isolation(copy / 'server.py', root / 'state', trace_path,
                                            user_approval)
    check_approval_permissions()


if __name__ == '__main__':
    asyncio.run(main())
