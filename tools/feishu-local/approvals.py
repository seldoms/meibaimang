"""写操作的一次性本机批准记录，不保存任何认证信息。"""

import hashlib
import json
import os
import re
import secrets
import stat
import time
from datetime import datetime, timezone
from pathlib import Path


ID = re.compile(r'[A-Za-z0-9_-]{16,64}')
TTL = 15 * 60


class ApprovalError(Exception):
    pass


def default_root() -> Path:
    base = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
    return base / 'feishu-local-mcp'


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(operation: str, identity: str, risk: str, inputs: dict) -> str:
    return hashlib.sha256(encode({
        'operation': operation, 'identity': identity, 'risk': risk, 'inputs': inputs,
    }).encode()).hexdigest()


def ensure_directory(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    except OSError:
        raise ApprovalError('批准目录不可用。') from None
    if path.is_symlink() or not path.is_dir():
        raise ApprovalError('批准目录不可用。')
    try:
        os.chmod(path, 0o700)
    except OSError:
        raise ApprovalError('批准目录不可写。') from None


def write_new(path: Path, value: dict) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags, 0o600)
    except FileExistsError:
        raise
    except OSError:
        raise ApprovalError('无法写入批准记录；请检查本机批准目录权限。') from None
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(encode(value).encode())
            stream.flush()
            os.fsync(stream.fileno())
    except OSError:
        raise ApprovalError('无法写入批准记录；请检查本机批准目录权限。') from None


def read_json(path: Path) -> dict:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise
    except OSError:
        raise ApprovalError('批准记录不可读或不是普通文件。') from None
    try:
        with os.fdopen(descriptor, 'rb') as stream:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_size > 1_000_000:
                raise ApprovalError('批准记录不可用。')
            try:
                value = json.loads(stream.read(1_000_001))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ApprovalError('批准记录格式损坏。') from None
    except OSError:
        raise ApprovalError('批准记录不可读。') from None
    if not isinstance(value, dict):
        raise ApprovalError('批准记录格式损坏。')
    return value


class Store:
    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else default_root()
        for name in ('pending', 'approved', 'used', 'rejected'):
            ensure_directory(self.root / name)

    def _path(self, folder: str, request_id: str) -> Path:
        if not ID.fullmatch(request_id):
            raise ApprovalError('批准编号格式不正确。')
        return self.root / folder / f'{request_id}.json'

    def _present(self, folder: str, request_id: str) -> bool:
        return self._path(folder, request_id).exists()

    def create(self, operation: str, identity: str, risk: str, inputs: dict) -> dict:
        if risk not in ('write', 'high-risk-write'):
            raise ApprovalError('只读操作不需要批准。')
        request_id = secrets.token_urlsafe(18)
        created = int(time.time())
        request = {
            'version': 1, 'id': request_id, 'created_at': created, 'expires_at': created + TTL,
            'operation': operation, 'identity': identity, 'risk': risk, 'inputs': inputs,
            'digest': digest(operation, identity, risk, inputs),
        }
        write_new(self._path('pending', request_id), request)
        return request

    def load(self, request_id: str) -> dict:
        try:
            request = read_json(self._path('pending', request_id))
        except FileNotFoundError:
            raise ApprovalError('批准请求不存在或已处理。') from None
        required = ('version', 'id', 'created_at', 'expires_at', 'operation', 'identity', 'risk',
                    'inputs', 'digest')
        if (request.get('version') != 1 or request.get('id') != request_id
                or any(key not in request for key in required)
                or not isinstance(request.get('inputs'), dict)
                or request.get('identity') not in ('bot', 'user')
                or request.get('risk') not in ('write', 'high-risk-write')):
            raise ApprovalError('批准记录不完整。')
        expected = digest(request['operation'], request['identity'], request['risk'], request['inputs'])
        if not secrets.compare_digest(str(request['digest']), expected):
            raise ApprovalError('批准记录已损坏，拒绝执行。')
        return request

    def approve(self, request_id: str, phrase: str) -> dict:
        request = self.load(request_id)
        if time.time() > request['expires_at']:
            raise ApprovalError('批准请求已过期，请重新准备。')
        if self._present('rejected', request_id):
            raise ApprovalError('该请求已被拒绝，不能批准。')
        if self._present('used', request_id):
            raise ApprovalError('该批准已经使用，不能再次批准。')
        required = 'APPROVE' if request['risk'] == 'high-risk-write' else 'y'
        if phrase.strip() != required:
            raise ApprovalError('确认文字不匹配，未批准。')
        approval = {
            'version': 1, 'id': request_id, 'approved_at': int(time.time()),
            'expires_at': request['expires_at'], 'digest': request['digest'],
            'operation': request['operation'], 'identity': request['identity'], 'risk': request['risk'],
        }
        try:
            write_new(self._path('approved', request_id), approval)
        except FileExistsError:
            raise ApprovalError('该请求已经批准，不能重复批准。') from None
        return request

    def reject(self, request_id: str) -> dict:
        request = self.load(request_id)
        if self._present('used', request_id):
            raise ApprovalError('该批准已经使用，不能再拒绝。')
        if self._present('approved', request_id):
            raise ApprovalError('该请求已经批准，不能再拒绝。')
        if self._present('rejected', request_id):
            raise ApprovalError('该请求已经拒绝，不能重复操作。')
        try:
            write_new(self._path('rejected', request_id), {
                'version': 1, 'id': request_id, 'rejected_at': int(time.time()),
                'digest': request['digest'], 'operation': request['operation'],
                'identity': request['identity'], 'risk': request['risk'],
            })
        except FileExistsError:
            raise ApprovalError('该请求已经处理。') from None
        return request

    def consume(self, request_id: str) -> dict:
        request = self.load(request_id)
        if time.time() > request['expires_at']:
            raise ApprovalError('批准请求已过期，请重新准备。')
        if self._present('rejected', request_id):
            raise ApprovalError('该请求已被拒绝，不能执行。')
        if self._present('used', request_id):
            raise ApprovalError('该批准已经使用，不能重放。')
        try:
            approval = read_json(self._path('approved', request_id))
        except FileNotFoundError:
            raise ApprovalError('请求尚未由本人批准。') from None
        if (approval.get('digest') != request['digest']
                or approval.get('operation') != request['operation']
                or approval.get('identity') != request['identity']
                or approval.get('risk') != request['risk']
                or time.time() > approval.get('expires_at', 0)):
            raise ApprovalError('批准记录与请求不一致或已过期。')
        try:
            write_new(self._path('used', request_id), {
                'version': 1, 'id': request_id, 'used_at': int(time.time()),
                'digest': request['digest'], 'operation': request['operation'],
                'identity': request['identity'], 'risk': request['risk'],
            })
        except FileExistsError:
            raise ApprovalError('该批准已经使用，不能重放。') from None
        return request

    def pending(self) -> list[dict]:
        result = []
        for path in sorted((self.root / 'pending').glob('*.json')):
            try:
                request_id = path.stem
                request = self.load(request_id)
                if (self.root / 'used' / path.name).exists() or (self.root / 'rejected' / path.name).exists():
                    continue
                result.append({
                    'id': request_id, 'operation': request['operation'],
                    'identity': request['identity'], 'risk': request['risk'],
                    'created_at': request['created_at'], 'expires_at': request['expires_at'],
                    'expired': time.time() > request['expires_at'],
                    'approved': (self.root / 'approved' / path.name).exists(),
                })
            except (ApprovalError, OSError):
                continue
        return result


def iso(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).astimezone().isoformat(timespec='seconds')
