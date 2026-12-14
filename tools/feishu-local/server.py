"""本机飞书共享 MCP：只读直调，写操作需本机人工批准。"""

import argparse
import asyncio
import json
import shlex
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

import approvals
import bridge


OPERATION = {'type': 'string', 'minLength': 1, 'maxLength': 160,
            'description': '先用 feishu_find 查询，再用 feishu_describe 核对。'}
INPUTS = {'type': 'object', 'description': '接口参数；不得包含认证信息、yes 或文件引用。',
          'additionalProperties': True}


def identity_schema(allow_user: bool) -> dict:
    return {'type': 'string', 'enum': ['bot', 'user'] if allow_user else ['bot'], 'default': 'bot',
            'description': ('bot 代表机器人，user 代表已登录的本人；不会隐式切换。'
                            if allow_user else
                            'bot 代表机器人；本机未启用 user 身份，避免把私人账号内容交给模型。')}


def failure(message: str, kind: str = 'rejected', operation: str | None = None) -> dict:
    result = {'ok': False, 'error': {'type': kind, 'message': message}}
    if operation:
        result['operation'] = operation
    return result


def result(value: dict) -> types.CallToolResult:
    text = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return types.CallToolResult(content=[types.TextContent(type='text', text=text)],
                                structuredContent=value, isError=not value.get('ok', True))


def tool_result(name: str, arguments: dict, store: approvals.Store, allow_user: bool) -> dict:
    if name == 'feishu_status':
        return {'ok': True, 'user_identity_enabled': allow_user,
                **bridge.auth_status(bool(arguments.get('include_scopes', False)))}
    if name == 'feishu_find':
        return {'ok': True, **bridge.find(arguments.get('query', ''), arguments.get('domain', ''),
                                          arguments.get('offset', 0), arguments.get('limit', 20),
                                          bool(arguments.get('include_unavailable', False)))}
    if name == 'feishu_describe':
        entry = bridge.describe(arguments['operation'])
        return {'ok': True, 'operation': entry}
    if name == 'feishu_read':
        operation = arguments['operation']
        identity = arguments.get('identity', 'bot')
        if identity == 'user' and not allow_user:
            return failure('user 身份默认未启用；如确实需要，由本人在启动参数中显式加 --allow-user。',
                           operation=operation)
        entry = bridge.describe(operation)
        if entry['risk'] != 'read':
            return failure('该操作不是只读，必须先准备并由本人批准。', operation=operation)
        return bridge.invoke(operation, identity, arguments.get('inputs', {}))
    if name == 'feishu_prepare_write':
        operation = arguments['operation']
        identity = arguments.get('identity', 'bot')
        if identity == 'user' and not allow_user:
            return failure('user 身份默认未启用；如确实需要，由本人在启动参数中显式加 --allow-user。',
                           operation=operation)
        entry, _, _ = bridge.prepare(operation, identity, arguments.get('inputs', {}))
        if entry['risk'] not in ('write', 'high-risk-write'):
            return failure('只读操作不需要准备批准，请直接使用 feishu_read。', operation=operation)
        request = store.create(operation, identity, entry['risk'], arguments.get('inputs', {}))
        command = shlex.join([
            str(Path(sys.executable)), '-I', '-B', str(HERE / 'server.py'),
            '--state', str(store.root.resolve()), 'approve', request['id'],
        ])
        return {
            'ok': True, 'status': 'pending', 'approval_id': request['id'],
            'operation': operation, 'identity': identity, 'risk': entry['risk'],
            'inputs': request['inputs'], 'expires_at': approvals.iso(request['expires_at']),
            'executed': False, 'approval_command': command,
            'next_step': '把 operation、risk、identity、inputs 和 approval_command 展示给本人；'
                         '本人批准后再调用 feishu_apply_write。不要代替本人执行 approve。',
        }
    if name == 'feishu_apply_write':
        request_id = arguments['approval_id']
        request = store.load(request_id)
        if request['identity'] == 'user' and not allow_user:
            return failure('user 身份默认未启用；不能执行个人身份写请求。', operation=request['operation'])
        request = store.consume(request_id)
        response = bridge.invoke(request['operation'], request['identity'], request['inputs'], confirmed=True)
        response['approval_id'] = request_id
        if not response.get('ok'):
            response['notice'] = '本次批准已消费；失败后需重新准备，不能自动重试。'
        return response
    if name == 'feishu_pending_writes':
        items = [item for item in store.pending() if allow_user or item['identity'] == 'bot']
        return {'ok': True, 'items': items, 'now': int(time.time())}
    return failure('未知工具。', kind='unknown_tool')


def service(store: approvals.Store, allow_user: bool = False) -> Server:
    identity = identity_schema(allow_user)
    server = Server(
        'feishu-local', version='0.1.0',
        instructions='本机飞书能力网关。默认只允许 bot 身份；user 身份必须在启动参数中显式开启。'
                     '只读操作直接调用；写操作严格走 prepare → 本人终端 approve → apply，'
                     '不得代替本人确认，不得要求或传递任何密钥。',
    )
    tools = [
        types.Tool(
            name='feishu_status',
            description='查看本机飞书认证状态、可选 user scopes 和操作目录规模。'
                        '静态目录不代表实际授权，调用失败时的 missing_scopes 才是权威结果。',
            inputSchema={'type': 'object', 'additionalProperties': False,
                         'properties': {'include_scopes': {'type': 'boolean', 'default': False}}},
            annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True),
        ),
        types.Tool(
            name='feishu_find',
            description='按中文关键词或业务域检索飞书操作目录，例如“搜索消息”“任务”“文档”。',
            inputSchema={'type': 'object', 'additionalProperties': False,
                         'properties': {
                             'query': {'type': 'string', 'default': ''},
                             'domain': {'type': 'string', 'enum': [''] + sorted(bridge.DOMAINS)},
                             'offset': {'type': 'integer', 'minimum': 0, 'default': 0},
                             'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50, 'default': 20},
                             'include_unavailable': {'type': 'boolean', 'default': False},
                         }},
            annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                              openWorldHint=False),
        ),
        types.Tool(
            name='feishu_describe',
            description='查看一个操作的精确参数、风险级别、支持身份、scope 和帮助。',
            inputSchema={'type': 'object', 'additionalProperties': False,
                         'properties': {'operation': OPERATION}, 'required': ['operation']},
            annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                              openWorldHint=False),
        ),
        types.Tool(
            name='feishu_read',
            description='执行只读飞书操作。identity 默认 bot；不会自动回退到 user。'
                        '写操作会在这里被拒绝。',
            inputSchema={'type': 'object', 'additionalProperties': False,
                         'properties': {'operation': OPERATION, 'identity': identity, 'inputs': INPUTS},
                         'required': ['operation']},
            annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                              openWorldHint=True),
        ),
        types.Tool(
            name='feishu_prepare_write',
            description='准备写操作但绝不执行。返回 approval_id 和本机批准命令；'
                        '用户本人运行命令批准后，才能调用 feishu_apply_write。',
            inputSchema={'type': 'object', 'additionalProperties': False,
                         'properties': {'operation': OPERATION, 'identity': identity, 'inputs': INPUTS},
                         'required': ['operation']},
            annotations=types.ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                              openWorldHint=False),
        ),
        types.Tool(
            name='feishu_apply_write',
            description='执行已经由本机本人批准的一次性写请求。没有批准、已消费、已过期或内容变化都会失败。',
            inputSchema={'type': 'object', 'additionalProperties': False,
                         'properties': {'approval_id': {'type': 'string', 'minLength': 16, 'maxLength': 64}},
                         'required': ['approval_id']},
            annotations=types.ToolAnnotations(readOnlyHint=False, destructiveHint=True,
                                              idempotentHint=False, openWorldHint=True),
        ),
        types.Tool(
            name='feishu_pending_writes',
            description='列出尚未使用的写请求及其是否已批准或过期。',
            inputSchema={'type': 'object', 'additionalProperties': False, 'properties': {}},
            annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                              openWorldHint=False),
        ),
    ]

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return tools

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> types.CallToolResult:
        try:
            return result(tool_result(name, arguments, store, allow_user))
        except bridge.Rejected as error:
            return result(failure(str(error)))
        except approvals.ApprovalError as error:
            return result(failure(str(error), kind='approval'))
        except (KeyError, TypeError, ValueError, OSError, RecursionError):
            return result(failure('工具未启用、参数不完整或本机状态不可用；请核对后重试。'))

    return server


async def run(store: approvals.Store, allow_user: bool = False) -> None:
    server = service(store, allow_user)
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


def print_request(request: dict) -> None:
    print(f"批准编号：{request['id']}")
    print(f"操作：{request['operation']}")
    print(f"身份：{request['identity']}")
    print(f"风险：{request['risk']}")
    print(f"过期：{approvals.iso(request['expires_at'])}")
    print('参数：')
    print(json.dumps(request['inputs'], ensure_ascii=False, indent=2, sort_keys=True))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--state', type=Path, help='批准记录目录，默认使用 XDG state')
    parser.add_argument('--allow-user', action='store_true',
                        help='允许模型显式使用已登录的本人身份；默认只允许 bot')
    commands = parser.add_subparsers(dest='command')
    serve = commands.add_parser('serve', help='启动 stdio MCP（默认）')
    serve.add_argument('--allow-user', action='store_true', dest='serve_allow_user',
                       help='允许模型显式使用已登录的本人身份')
    approve = commands.add_parser('approve', help='由本人在终端批准一个写请求')
    approve.add_argument('approval_id')
    reject = commands.add_parser('reject', help='拒绝一个写请求')
    reject.add_argument('approval_id')
    commands.add_parser('pending', help='列出待处理写请求')
    options = parser.parse_args()

    store = approvals.Store(options.state)
    allow_user = bool(options.allow_user or getattr(options, 'serve_allow_user', False))
    if options.command in (None, 'serve'):
        asyncio.run(run(store, allow_user))
        return 0
    if options.command == 'pending':
        print(json.dumps(store.pending(), ensure_ascii=False, indent=2))
        return 0
    try:
        if options.command == 'reject':
            request = store.reject(options.approval_id)
            print(f"已拒绝：{request['operation']}")
            return 0
        request = store.load(options.approval_id)
        print_request(request)
        if not sys.stdin.isatty():
            raise approvals.ApprovalError('批准必须在交互式终端中完成；请在本机终端直接运行批准命令。')
        required = 'APPROVE' if request['risk'] == 'high-risk-write' else 'y'
        if request['risk'] == 'high-risk-write':
            print('\n⚠️ 这是高风险写操作。请核对操作、身份和全部参数。')
        try:
            phrase = input(f"确认执行请输入 {required}，其他输入取消：")
        except EOFError:
            phrase = ''
        store.approve(options.approval_id, phrase)
        print('已批准。回到 Agent 调用 feishu_apply_write；批准只能用一次。')
        return 0
    except approvals.ApprovalError as error:
        print(f"未批准：{error}", file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
