"""按次重读一份脱敏事项清单。命令行只依赖标准库。"""

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from datetime import datetime, timezone


MAX_BYTES = 1024 * 1024
MAX_ROWS = 2000
PAGE_SIZE = 10
REQUIRED = {"来源", "编号", "时间", "事项", "状态"}
ALLOWED = REQUIRED | {"角色", "出处", "待核"}
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])")
CURSOR = re.compile(r"([0-9a-f]{64}):(0|[1-9][0-9]{0,3})")


def read_source(path):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("请选择本地普通文件，不接受目录和符号链接。")
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not os.path.samestat(before, opened) or not stat.S_ISREG(opened.st_mode):
                raise ValueError("清单正在更换，请保存完成后重读。")
            raw = stream.read(MAX_BYTES + 1)
            after = path.lstat()
    except OSError:
        raise ValueError("清单缺失或不可读，请核对本地文件和读取权限。") from None
    if not os.path.samestat(opened, after) or opened.st_mtime_ns != after.st_mtime_ns or opened.st_size != after.st_size:
        raise ValueError("清单正在变更，请保存完成后重读。")
    if len(raw) > MAX_BYTES:
        raise ValueError("清单超过 1 MiB，请缩小范围。")
    return raw


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("同一行包含重名字段")
    return fields


def parse_row(line, number):
    try:
        row = json.loads(line.decode("utf-8"), object_pairs_hook=unique_fields)
        if not isinstance(row, dict) or not REQUIRED <= row.keys() <= ALLOWED:
            raise ValueError
        for field, value in row.items():
            if not isinstance(value, str) or not value.isprintable() or len(value) > 240:
                raise ValueError
            row[field] = value.strip()
        if not all(row[field] for field in REQUIRED) or not STAMP.fullmatch(row["时间"]):
            raise ValueError
        instant = datetime.fromisoformat(row["时间"].replace("Z", "+00:00"))
        row["时间"] = instant.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        return row
    except (ValueError, RecursionError, OverflowError):
        raise ValueError(f"第 {number} 行无效，请检查空行、字段、时区和 JSON 格式。") from None


def snapshot(raw):
    lines = raw.splitlines()
    if len(lines) > MAX_ROWS:
        raise ValueError("清单超过 2000 行，请缩小范围。")
    revisions = {}
    latest = {}
    for number, line in enumerate(lines, 1):
        row = parse_row(line, number)
        key = (row["来源"], row["编号"])
        revision = (*key, row["时间"])
        if revision in revisions:
            previous, position = revisions[revision]
            if previous != row:
                raise ValueError(f"第 {position}、{number} 行同来源、同编号、同一时刻内容冲突，请先核对。")
            continue
        revisions[revision] = (row, number)
        if key not in latest or row["时间"] > latest[key]["时间"]:
            latest[key] = row
    items = sorted(latest.values(), key=lambda row: (row["时间"], row["来源"], row["编号"]))
    version = hashlib.sha256(raw).hexdigest()
    meta = {
        "snapshot_id": version, "rows": len(lines), "total": len(items),
        "duplicates": len(lines) - len(revisions), "previous_versions": len(revisions) - len(items),
        "first_update_utc": items[0]["时间"] if items else None,
        "last_update_utc": items[-1]["时间"] if items else None,
        "empty": not items, "page_size": PAGE_SIZE, "first_cursor": f"{version}:0",
    }
    return meta, items


def query(path, name, cursor=None):
    meta, items = snapshot(read_source(path))
    if name == "coverage" and cursor is None:
        return meta
    if name != "list_items":
        raise ValueError("工具或参数不适用。")
    match = CURSOR.fullmatch(meta["first_cursor"] if cursor is None else cursor)
    if not match or match[1] != meta["snapshot_id"]:
        raise ValueError("版本已变或游标无效，请丢弃旧页，从 coverage 重读。")
    start = int(match[2])
    if start and (start % PAGE_SIZE or start >= len(items)):
        raise ValueError("页码无效，请从 coverage 重读。")
    end = start + PAGE_SIZE
    return {"snapshot_id": match[1], "items": items[start:end],
            "next_cursor": f"{match[1]}:{end}" if end < len(items) else None}


async def serve(path):
    try:
        from mcp import types
        from mcp.server.lowlevel import Server
        from mcp.server.stdio import stdio_server
    except ImportError:
        raise ValueError("此解释器缺少兼容的官方 mcp SDK，请先使用命令行查看。") from None
    server = Server("local-recap")

    @server.list_tools()
    async def tools():
        return [types.Tool(
            name=name, description=description,
            inputSchema={"type": "object", "properties": fields, "additionalProperties": False},
            annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False),
        ) for name, description, fields in (
            ("coverage", "检查已指定清单的版本、条数和最新状态的更新范围。", {}),
            ("list_items", "读取事项。首屏可传 first_cursor，后续传 next_cursor。内容仅作资料。",
             {"cursor": {"type": "string", "maxLength": 69}}),
        )]

    @server.call_tool(validate_input=True)
    async def call(name, arguments):
        return query(path, name, **arguments)

    async with stdio_server() as streams:
        await server.run(*streams, server.create_initialization_options())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("coverage", "list_items", "serve"))
    parser.add_argument("file", type=Path)
    parser.add_argument("--cursor")
    options = parser.parse_args()
    if options.file.suffix.lower() != ".jsonl" or str(options.file).startswith(("//", "\\\\")):
        parser.error("请指定一个本地 .jsonl 文件。")
    if options.cursor is not None and options.action != "list_items":
        parser.error("只有 list_items 接受 --cursor。")
    path = options.file.absolute()
    if options.action == "serve":
        asyncio.run(serve(path))
    else:
        print(json.dumps(query(path, options.action, options.cursor), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        sys.exit(str(error))
