"""从标准输入读取脱敏报表数据，在本地新建可离线打开的 HTML。"""

from html import escape
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys


MAX_BYTES = 1024 * 1024
MAX_ROWS = 1000
METRICS = ('期间', '来源', '指标', '数值', '单位', '覆盖', '依据')
ITEMS = ('期间', '来源', '事项', '进展', '待核', '依据')
FINDINGS = ('发现', '依据')
NUMBER = re.compile(r'[0-9]{1,12}(?:\.[0-9]{1,6})?')
ALIGNMENT = re.compile(r':?-+:?')
CONTROLS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]')
TEMPLATE = Path(__file__).resolve().parent.parent / 'assets' / 'report.html'
INPUT_TAG = re.compile(r'''<textarea\b[^>]*\sid\s*=\s*["']input["'][^>]*>''', re.IGNORECASE)
FENCE = re.compile(r'```(?:text|txt|plaintext|markdown|md|tsv)?', re.IGNORECASE)
DEVICE = re.compile(r'CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]', re.IGNORECASE)


def data_lines(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError('输入超过 1 MiB，请按时间或来源分批。')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ValueError('输入编码有误，请改用 UTF-8。') from None
    if CONTROLS.search(text):
        raise ValueError('输入中有控制字符，请改用纯文本。')
    fenced = closed = started = False
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip(' \u3000')
        if not line:
            continue
        if not started and FENCE.fullmatch(line):
            fenced = started = True
            continue
        if fenced and not closed and line == '```':
            closed = True
            continue
        if closed or line.startswith('```'):
            raise ValueError(f'第 {number} 行超出数据块，请只保留一个完整的纯文本数据块。')
        started = True
        line = line.replace('｜', '|')
        if '\t' in line and '|' in line:
            raise ValueError(f'第 {number} 行混用竖线和制表符，请只用一种分隔符。')
        if line.startswith('|') and line.endswith('|'):
            line = line[1:-1]
        delimiter = '\t' if '\t' in line else '|'
        yield number, tuple(cell.strip() for cell in line.split(delimiter, len(METRICS)))
    if fenced and not closed:
        raise ValueError('数据块缺少结束标记，请补齐或去掉首尾标记。')


def check_metric(cells, number, records, units):
    period, source, metric, value, unit, coverage, evidence = cells
    if coverage not in ('完整', '部分', '缺失'):
        raise ValueError(f'第 {number} 行的覆盖只能填完整、部分或缺失。')
    if coverage == '缺失':
        if value:
            raise ValueError(f'第 {number} 行标了缺失，数值应留空。')
    elif not NUMBER.fullmatch(value):
        raise ValueError(f'第 {number} 行需填非负十进制数，整数最多 12 位，小数最多 6 位。')
    key = (period, source, metric)
    if key in records:
        raise ValueError(f'第 {number} 行与第 {records[key]} 行的期间、来源和指标重复，请先核对。')
    records[key] = number
    if unit != units.setdefault((source, metric), unit):
        raise ValueError(f'第 {number} 行的单位与同来源、同指标的其他行不一致。')


def normalize(raw):
    header = None
    tables = set()
    output = []
    records = {}
    units = {}
    row_count = table_rows = 0
    demo = None
    separator_allowed = False
    for number, cells in data_lines(raw):
        if cells in (METRICS, ITEMS, FINDINGS):
            if header and not table_rows:
                raise ValueError(f'第 {number} 行之前有空表，请补充数据或去掉空表。')
            if cells in tables:
                raise ValueError(f'第 {number} 行表头重复，请把同类数据放在同一张表。')
            header = cells
            tables.add(header)
            table_rows = 0
            separator_allowed = True
        else:
            if not header:
                raise ValueError(f'第 {number} 行缺少正确表头，请连同原表头一起复制。')
            if len(cells) != len(header):
                raise ValueError(f'第 {number} 行应有 {len(header)} 列，请检查分隔符和空列。')
            if all(ALIGNMENT.fullmatch(cell) for cell in cells):
                if not separator_allowed:
                    raise ValueError(f'第 {number} 行的对齐分隔线只能紧跟表头出现一次。')
                separator_allowed = False
                continue
            separator_allowed = False
            for field, cell in zip(header, cells):
                if not cell and field not in ('待核', '数值'):
                    raise ValueError(f'第 {number} 行的“{field}”不能为空。')
            marked = cells[-1].startswith('虚构示例·')
            if demo is not None and demo != marked:
                raise ValueError(f'第 {number} 行混合了示例和其他资料，请分开生成报表。')
            demo = marked
            if header == METRICS:
                check_metric(cells, number, records, units)
            row_count += 1
            table_rows += 1
            if row_count > MAX_ROWS:
                raise ValueError('数据超过 1000 行，请按时间或来源分批。')
        output.append('|'.join(cells))
    if header and not table_rows:
        raise ValueError('最后一张表为空，请补充数据或去掉空表。')
    if not tables.intersection((METRICS, ITEMS)):
        raise ValueError('请至少提供一行带表头的指标或事项，不能只填发现。')
    return '\n'.join(output)


def render(template, data):
    inputs = list(INPUT_TAG.finditer(template))
    if len(inputs) != 1 or not template.startswith('</textarea>', inputs[0].end()):
        raise ValueError('报表模板缺少唯一的空白输入框，请检查技能包是否完整。')
    position = inputs[0].end()
    return template[:position] + escape(data) + template[position:]


def check_path(path):
    if path.suffix.lower() != '.html' or str(path).startswith(('//', '\\\\')):
        raise ValueError('请指定本地新文件名，并以 .html 结尾。')
    if isinstance(path, PureWindowsPath):
        if path.drive and not path.root:
            raise ValueError('请使用本地完整路径或不含盘符的相对路径。')
        for part in path.parts[1 if path.anchor else 0:]:
            if part != '..' and (':' in part or part.endswith((' ', '.')) or DEVICE.fullmatch(part.split('.')[0].rstrip())):
                raise ValueError('请使用普通 Windows 文件名，避开设备名、数据流和尾部空格。')


def check_local_entry(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('请选择本地实际文件和目录，不要使用链接路径。')
    return info


def open_local(path, create=False):
    check_path(path)
    target = path.absolute()
    check_path(target)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL if create else os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0)
    flags |= getattr(os, 'O_BINARY', 0)
    if os.name == 'nt' or os.open not in os.supports_dir_fd or not hasattr(os, 'O_NOFOLLOW'):
        for parent in reversed(target.parents):
            check_local_entry(parent)
        if not create and not stat.S_ISREG(check_local_entry(target).st_mode):
            raise ValueError('报表模板需为本地普通文件。')
        return os.open(target, flags, 0o600)
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(target.anchor, directory_flags)
    try:
        for part in target.parts[1:-1]:
            parent = directory
            directory = os.open(part, directory_flags, dir_fd=parent)
            os.close(parent)
        return os.open(target.name, flags | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    finally:
        os.close(directory)


def read_template():
    try:
        with os.fdopen(open_local(TEMPLATE), 'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError('报表模板需为本地普通文件。')
            return stream.read().decode('utf-8')
    except (OSError, UnicodeError):
        raise ValueError('无法读取报表模板，请保留技能包内的 assets/report.html 原文件。') from None


def main():
    if len(sys.argv) != 2:
        raise ValueError('用法为 python3 -B scripts/report.py 新报表.html，数据从标准输入读取。')
    data = normalize(sys.stdin.buffer.read(MAX_BYTES + 1))
    page = render(read_template(), data)
    with os.fdopen(open_local(Path(sys.argv[1]), create=True), 'wb') as stream:
        stream.write(page.encode('utf-8'))
    print('已新建离线报表，请在浏览器中打开核对。')


if __name__ == '__main__':
    if os.name == 'nt':
        for console in (sys.stdout, sys.stderr):
            if not console.isatty():
                console.reconfigure(encoding='utf-8')
    try:
        main()
    except FileExistsError:
        sys.exit('目标已存在，请换一个新文件名。')
    except (OSError, RuntimeError):
        sys.exit('无法读写，请检查输入和输出目录、可用空间及权限，不要使用链接路径。')
    except ValueError as error:
        sys.exit(str(error))
