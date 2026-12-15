"""离线验收：归一化、去重、冲突、覆盖、报表生成与拒绝覆盖。全部使用虚构数据。"""

import csv
import io
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SCRIPT = HERE / 'messages.py'
DEMOS = ROOT / 'demos' / 'messages'


def run(*args, expect_ok=True):
    result = subprocess.run([sys.executable, '-B', str(SCRIPT), *map(str, args)],
                            capture_output=True, text=True)
    if expect_ok:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0
    return result


def load_csv(path):
    with path.open(encoding='utf-8', newline='') as stream:
        return list(csv.DictReader(stream))


def main():
    with TemporaryDirectory() as folder:
        base = Path(folder)

        wechat_out = base / 'wechat'
        run('--input', DEMOS / 'wechat-excerpt.csv',
            '--coverage', '2026-03:完整,2026-04:完整', '--demo', '--out', wechat_out)
        rows = load_csv(wechat_out / 'messages.normalized.csv')
        assert len(rows) == 16
        recon = json.loads((wechat_out / 'reconciliation.json').read_text(encoding='utf-8'))
        assert recon['totals']['duplicates'] == 1
        assert recon['coverage_by_month']['2026-05'] == '部分'
        roles = {row['sender_role'] for row in rows}
        assert {'self', 'other', 'bot', 'system'} <= roles
        assert any(row['kind'] == 'recalled' for row in rows)
        data = (wechat_out / 'report-data.txt').read_text(encoding='utf-8')
        assert data.count('虚构示例·') >= 10
        assert '2026-05' in data and '|部分|' in data
        assert '少 2 条（-50%）' in data
        page = (wechat_out / 'report.html').read_text(encoding='utf-8')
        assert '虚构示例' in page and '<textarea' in page
        print('微信 CSV 演示：去重、角色分类、撤回、覆盖缺省、数据块 OK')

        feishu_out = base / 'feishu'
        run('--input', DEMOS / 'feishu-page1.json', DEMOS / 'feishu-page2.json',
            '--format', 'feishu-json', '--platform', '飞书', '--identity', 'bot',
            '--self-id', 'ou_demo_self', '--coverage', '2026-03:完整,2026-04:完整',
            '--demo', '--out', feishu_out)
        rows = load_csv(feishu_out / 'messages.normalized.csv')
        assert len(rows) == 9
        by_id = {row['message_id']: row for row in rows}
        assert by_id['om_demo_001']['sender_role'] == 'self'
        assert by_id['om_demo_002']['sender_role'] == 'other'
        assert by_id['om_demo_003']['sender_role'] == 'system'
        assert by_id['om_demo_005']['sender_role'] == 'bot'
        assert by_id['om_demo_008']['kind'] == 'recalled'
        assert by_id['om_demo_004']['text'].startswith('评审结论')
        recon = json.loads((feishu_out / 'reconciliation.json').read_text(encoding='utf-8'))
        assert recon['totals']['duplicates'] == 1
        print('飞书 JSON 演示：分页去重、身份区分、post 抽取、撤回 OK')

        wxhtml_out = base / 'wechat-html'
        run('--input', DEMOS / 'wechat-export.html', '--format', 'wechat-html',
            '--platform', '微信', '--identity', '本人导出',
            '--coverage', '2026-03:完整,2026-04:部分', '--demo', '--out', wxhtml_out)
        rows = load_csv(wxhtml_out / 'messages.normalized.csv')
        assert len(rows) == 13
        by_id = {row['message_id']: row for row in rows}
        assert by_id['2']['sender_role'] == 'self'
        assert by_id['1']['sender_role'] == 'other'
        assert by_id['5']['kind'] == 'voice' and by_id['5']['text'] == ''
        assert by_id['6']['kind'] == 'image'
        assert by_id['3']['kind'] == 'file' and by_id['3']['text'] == '盘点表v2.xlsx'
        assert by_id['9']['kind'] == 'card' and by_id['9']['text'] == '供应商丙'
        assert by_id['7']['text'].startswith('「本人：')
        assert by_id['12']['kind'] == 'recalled' and by_id['12']['sender_role'] == 'system'
        assert by_id['8']['timestamp'] == '2026-03-05T18:02:00+08:00'
        assert by_id['13']['timestamp'] == '2026-04-02T14:30:00+08:00'
        assert all(row['conversation'] == '工作群A（虚构示例）' for row in rows)
        recon = json.loads((wxhtml_out / 'reconciliation.json').read_text(encoding='utf-8'))
        assert recon['totals']['duplicates'] == 1
        assert recon['totals']['invalid_time'] == 1
        assert recon['totals']['undated_system'] == 1
        assert by_id['12']['timestamp'] == ''
        data = (wxhtml_out / 'report-data.txt').read_text(encoding='utf-8')
        assert '虚构示例·' in data and '2026-04' in data
        page = (wxhtml_out / 'report.html').read_text(encoding='utf-8')
        assert '虚构示例' in page
        print('WechatExporter HTML 演示：左右角色、12小时制、语音/图片/文件/名片、引用、撤回、去重 OK')

        async_html = base / 'async.html'
        async_html.write_text(
            '<html><body><span class="sname">群B</span>'
            '<div class="msg chat right " msgid="1" msgtype="1">'
            '<div class="nt-box"><span class="dspname right">本人</span> 2026-03-01 09:00:00 AM</div>'
            '<div class="content-box"><span class="msg-text">首页消息</span></div></div>'
            '<script>window.moreWechatMsgs = [{"msgid": 2}];</script>'
            '<script>var asyncLoadingType = "onscroll";</script>'
            '</body></html>', encoding='utf-8')
        async_out = base / 'async'
        run('--input', async_html, '--format', 'wechat-html', '--out', async_out)
        recon = json.loads((async_out / 'reconciliation.json').read_text(encoding='utf-8'))
        assert any('异步加载' in problem for problem in recon['problems'])
        no_msg_html = base / 'plain.html'
        no_msg_html.write_text('<html><body><p>不是导出文件</p></body></html>', encoding='utf-8')
        refuse_html = run('--input', no_msg_html, '--format', 'wechat-html',
                          '--out', base / 'plain', expect_ok=False)
        assert 'WechatExporter' in refuse_html.stderr
        print('异步分页告警、非导出 HTML 拒绝 OK')

        refuse = run('--input', DEMOS / 'wechat-excerpt.csv', '--demo', '--out', wechat_out,
                     expect_ok=False)
        assert '已存在' in refuse.stderr
        print('拒绝覆盖既有输出目录 OK')

        conflict_csv = base / 'conflict.csv'
        conflict_csv.write_text(
            'message_id,conversation,timestamp,sender_role,text\n'
            'm1,群A,2026-03-01 09:00,self,第一版\n'
            'm1,群A,2026-03-01 09:00,self,改过的第二版\n'
            'm2,群A,2026-03-01 09:00,self,第一版\n'
            ',群A,不是时间,self,坏时间\n'
            'm3,,2026-03-01 10:00,self,缺会话\n',
            encoding='utf-8')
        conflict_out = base / 'conflict'
        run('--input', conflict_csv, '--platform', '微信', '--out', conflict_out)
        recon = json.loads((conflict_out / 'reconciliation.json').read_text(encoding='utf-8'))
        assert recon['totals']['id_conflicts'] == 1
        assert recon['totals']['invalid_time'] == 1
        assert recon['totals']['no_conversation'] == 1
        assert recon['totals']['kept_rows'] == 3
        assert len(recon['problems']) == 3
        rows = load_csv(conflict_out / 'messages.normalized.csv')
        assert sum('#conflict' in row['message_id'] for row in rows) == 1
        data = (conflict_out / 'report-data.txt').read_text(encoding='utf-8')
        assert '虚构示例' not in data
        print('编号冲突保留、坏时间与缺会话待核、真实数据不带演示标记 OK')

        inject_csv = base / 'inject.csv'
        inject_csv.write_text(
            'message_id,conversation,timestamp,sender_role,text\n'
            'm1,群A,2026-03-01 09:00,self,</textarea><script>alert(1)</script>\n',
            encoding='utf-8')
        inject_out = base / 'inject'
        run('--input', inject_csv, '--platform', '微信',
            '--identity', '</textarea><script>alert(2)</script>', '--out', inject_out)
        page = (inject_out / 'report.html').read_text(encoding='utf-8')
        assert '<script>alert(1)</script>' not in page
        assert '<script>alert(2)</script>' not in page
        assert '&lt;/textarea&gt;&lt;script&gt;alert(2)&lt;/script&gt;' in page
        rows = load_csv(inject_out / 'messages.normalized.csv')
        assert rows[0]['text'] == '</textarea><script>alert(1)</script>'
        print('HTML 注入转义 OK')

        ts_csv = base / 'ts.csv'
        ts_csv.write_text(
            'message_id,conversation,timestamp,sender_role,text\n'
            'm1,群A,1772414040,self,秒时间戳\n'
            'm2,群A,1772414040000,self,毫秒时间戳\n'
            'm3,群A,2026-03-02T09:14:00+08:00,self,ISO\n',
            encoding='utf-8')
        ts_out = base / 'ts'
        run('--input', ts_csv, '--platform', '微信', '--out', ts_out)
        rows = load_csv(ts_out / 'messages.normalized.csv')
        assert len(rows) == 3
        assert all(row['timestamp'].startswith('2026-03-02T09:14') for row in rows)
        print('秒/毫秒/ISO 时间戳归一 OK')

    print('消息流水线离线验收全部通过')


if __name__ == '__main__':
    main()
