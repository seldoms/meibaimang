#!/usr/bin/env python3
"""年度回放技能的冒烟测试：不联网，只用临时目录和虚构数据。"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REVIEW = HERE / "review.py"


def run(args, expect=0):
    result = subprocess.run(
        [sys.executable, str(REVIEW), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    if result.returncode != expect:
        raise AssertionError(
            f"review.py 返回 {result.returncode}，期望 {expect}\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    return result


def assert_true(condition, message):
    if not condition:
        raise AssertionError(message)


def test_demo(tmp):
    out = tmp / "demo-out"
    run([
        "--input", str(ROOT / "demo" / "events.csv"),
        "--notes", str(ROOT / "demo" / "notes.md"),
        "--out", str(out),
        "--year", "2026",
        "--name", "示例用户",
    ])
    for name in ("summary.json", "overview.html", "cards.html",
                 "obsidian/年度回放 2026.md", "obsidian/年度回放看板.md"):
        assert_true((out / name).is_file(), f"缺少输出：{name}")

    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert_true(summary["year"] == 2026, "年份错误")
    assert_true(summary["totals"]["deduped"] == 24, f"去重后应为 24，实际 {summary['totals']['deduped']}")
    assert_true(summary["totals"]["duplicates"] == 1, "重复记录计数错误")
    assert_true(summary["coverage"]["out_of_year_rows"] == 1, "越界年份计数错误")
    assert_true(summary["totals"]["active_days"] == 24, "活跃天数错误")
    assert_true(len(summary["months"]) == 12, "月份应固定 12 项")
    assert_true(len(summary["coverage"]["missing_months"]) == 0, "演示数据不应缺月")
    assert_true(sum(m["events"] for m in summary["months"]) == 24, "月度事件数不等于总数")
    assert_true(sum(c["events"] for c in summary["categories"].values()) == 24, "分类事件数不等于总数")
    assert_true(summary["time"]["explicit_events"] == 24, "演示数据应全部是明确时长")
    assert_true(summary["time"]["defaulted_events"] == 0, "演示数据不应有默认时长")
    assert_true(summary["timeline"], "故事线不应为空")
    assert_true(len(summary["sources"]) >= 3, "来源覆盖过少")
    assert_true(summary["keywords"], "关键词线索不应为空")
    assert_true(summary["top_people"], "人物排行不应为空")
    assert_true(summary["top_places"], "地点排行不应为空")
    assert_true(summary["top_work_events"], "工作事件排行不应为空")
    assert_true(all(e["category"] in ("work", "agent") for e in summary["top_work_events"]), "工作事件排行混入生活事件")
    assert_true(summary["work_people"] and summary["work_places"], "工作人物或地点排行不应为空")
    assert_true(any("去重" in c for c in summary["caveats"]), "caveats 应说明去重")
    assert_true(summary["coverage"]["notes"]["provided"] is True, "notes 应标记为已提供")

    overview = (out / "overview.html").read_text(encoding="utf-8")
    cards = (out / "cards.html").read_text(encoding="utf-8")
    assert_true("示例用户" in overview, "总览页缺少显示名称")
    assert_true("__SUMMARY_JSON__" not in overview, "总览页占位符未替换")
    assert_true("__SUMMARY_JSON__" not in cards, "分享卡占位符未替换")
    assert_true("http://" not in overview and "https://" not in overview, "总览页不应有外链")
    assert_true("http://" not in cards and "https://" not in cards, "分享卡不应有外链")
    assert_true(cards.count("slides.push(") >= 12, "分享卡模板页数过少")
    assert_true("今年辛苦了" in cards, "分享卡缺少收束文案")
    assert_true("今年你这么辛苦，一定挣了很多钱吧？" in cards, "分享卡缺少收入疯话")
    for private in ("阿岚", "小周", "城北医院", "星港项目启动", "年度汇报准备"):
        assert_true(private not in cards, f"分享卡源码泄露隐私：{private}")
    match = re.search(r'<script id="summary-data" type="application/json">(.*?)</script>', cards, re.S)
    assert_true(match is not None, "分享卡找不到内嵌数据")
    card_data = json.loads(match.group(1))
    assert_true(card_data["display_name"] == "我的 2026", "分享卡默认名称未脱敏")
    assert_true(card_data["privacy"]["redacted"] is True, "分享卡未标记脱敏")
    assert_true(12 <= card_data["card_pages"] <= 18, f"分享卡页数越界：{card_data['card_pages']}")
    for key in ("top_people", "top_places", "top_events", "top_work_events", "work_people",
                "work_places", "work_sources", "timeline", "sources"):
        assert_true(key not in card_data, f"分享卡内嵌数据仍含 {key}")
    assert_true("title" not in card_data["longest_event"], "分享卡最长事件仍含标题")
    assert_true(card_data["coverage"]["notes"]["redacted"] is True, "分享卡 notes 信息未脱敏")

    note = (out / "obsidian" / "年度回放 2026.md").read_text(encoding="utf-8")
    board = (out / "obsidian" / "年度回放看板.md").read_text(encoding="utf-8")
    assert_true("tags:" in note and "年度回放" in note, "Obsidian 笔记 frontmatter 错误")
    assert_true("[[年度回放看板]]" in note, "Obsidian 笔记缺少双链")
    assert_true("kanban-plugin: board" in board, "看板 frontmatter 错误")
    for col in ("## 待确认", "## 进行中", "## 已完成", "## 明年候选"):
        assert_true(col in board, f"看板缺少列：{col}")
    result = run([
        "--input", str(ROOT / "demo" / "events.csv"),
        "--out", str(out), "--year", "2026", "--name", "第二次演示",
    ], expect=2)
    assert_true("新目录" in result.stderr, "输出冲突应提醒指定新目录")
    assert_true((out / "overview.html").read_text(encoding="utf-8") == overview, "旧报表被覆盖")
    return summary


def test_chinese_headers_and_injection(tmp):
    csv_path = tmp / "中文表头.csv"
    csv_path.write_text(
        "\ufeff日期,分类,标题,时长(分钟),人物,地点,标签,状态\n"
        "2026年1月2日 09:30,工作,客户电话,90,阿岚,线上,城北医院;星港项目,已完成\n"
        "2026/2/3,生活,周末爬山,2小时,家人,北山,运动;周末,已完成\n"
        "2026-03-04 10:00,agent,整理提示词,45,我,在家,提示词;自动化,进行中\n",
        encoding="utf-8",
    )
    out = tmp / "cn-out"
    name = "注入测试</script><script>alert(1)</script>"
    run([
        "--input", str(csv_path),
        "--out", str(out),
        "--year", "2026",
        "--name", name,
    ])
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert_true(summary["totals"]["deduped"] == 3, "中文表头解析事件数错误")
    assert_true(summary["time"]["explicit_events"] == 3, "中文时长解析错误")
    assert_true(summary["time"]["estimated_total_minutes"] == 255, "中文时长加总错误")
    assert_true(summary["categories"]["work"]["events"] == 1, "中文分类映射错误")
    assert_true(summary["categories"]["life"]["events"] == 1, "中文生活分类映射错误")
    assert_true(summary["categories"]["agent"]["events"] == 1, "中文 Agent 分类映射错误")
    assert_true(any(k["word"] == "城北医院" for k in summary["keywords"]), "中文标签关键词解析错误")
    overview = (out / "overview.html").read_text(encoding="utf-8")
    cards = (out / "cards.html").read_text(encoding="utf-8")
    assert_true("</script><script>alert(1)</script>" not in overview, "总览页存在脚本注入")
    assert_true("</script><script>alert(1)</script>" not in cards, "分享卡存在脚本注入")
    assert_true("\\u003c/script" in overview or "&lt;/script" in overview, "HTML 未对名称转义")
    for private in ("城北医院", "星港项目", "阿岚", "客户电话"):
        assert_true(private not in cards, f"分享卡关键词或标签泄露隐私：{private}")


def test_empty_year(tmp):
    out = tmp / "empty-out"
    result = run([
        "--input", str(ROOT / "demo" / "events.csv"),
        "--out", str(out),
        "--year", "1999",
    ], expect=1)
    assert_true("没有可用事件" in result.stderr, "空年份应给出明确错误")


def test_replies_and_unknown_time(tmp):
    source = tmp / "节点.csv"
    source.write_text(
        "日期,结束时间,标题,来源,状态,详情,分类,人物,地点\n"
        "2026-04-05,09:10,交接单,渠道甲,已交付,待核,工作,角色甲,地点乙\n"
        "2026-04-05,09:10,交接单,渠道甲,已交付,待核,工作,角色甲,地点乙\n"
        "2026-04-05,09:10,交接单,渠道乙,已交付,待核,工作,角色甲,地点乙\n"
        "2026-04-05,09:10,交接单,渠道乙,未完成,待核,工作,角色甲,地点乙\n"
        "2026-04-05,09:10,交接单,渠道乙,未完成,退回修改,工作,角色甲,地点乙\n"
        "2026-04-05,,核对进度,渠道乙,已完成后重开,,工作,,\n"
        "2026-04-05,,二次提交,渠道乙,incomplete,,工作,,\n"
        "2026-04-05,, ,渠道乙,已完成,,工作,,\n",
        encoding="utf-8",
    )
    out = tmp / "nodes-out"
    run(["--input", str(source), "--out", str(out), "--year", "2026"])
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    totals = summary["totals"]
    timing = summary["time"]
    assert_true(totals["deduped"] == 6 and totals["duplicates"] == 1, "同题多来源或反向反馈被误删")
    assert_true(summary["coverage"]["invalid_rows"] == 1, "缺失标题不应补成事件")
    assert_true(timing["unknown_events"] == 6 and timing["known_events"] == 0, "仅有结束时间不应计算时长")
    assert_true(timing["estimated_total_minutes"] == timing["defaulted_events"] == 0, "未知时长不得补值")
    assert_true(not summary["longest_event"] and timing["average_minutes_per_active_day"] is None, "未知时长不算最长或日均")
    assert_true(all(row["minutes"] is None and row["minutes_source"] == "unknown" for row in summary["top_events"]), "未知时长应保持空值")
    assert_true({row["source"] for row in summary["top_events"]} == {"渠道甲", "渠道乙"}, "未保留来源")
    assert_true(summary["peak_month"]["month"] == "2026-04", "全缺时长应按记录数找峰值")
    board = (out / "obsidian/年度回放看板.md").read_text(encoding="utf-8")
    assert_true("- [x]" not in board and "已完成后重开" in board, "未完成、退回或混合状态不得勾选")
    note = (out / "obsidian/年度回放 2026.md").read_text(encoding="utf-8")
    assert_true("时长未知" in note and "1 月（缺） | — | —" in note, "缺月或时长缺失不应显示为零")
    cards = (out / "cards.html").read_text(encoding="utf-8")
    for private in ("渠道甲", "渠道乙", "角色甲", "地点乙", "交接单", "退回修改"):
        assert_true(private not in cards, f"分享卡泄露节点信息：{private}")


def test_duration_sources(tmp):
    source = tmp / "时长.csv"
    source.write_text(
        "date,end,title,minutes,status\n"
        "2026-02-01 09:00,18:00,九小时,,-\n"
        "2026-02-02 23:50,2026-02-03 00:10,有跨日依据,,已完成\n"
        "2026-02-03 09:00,10:00,以明确时长为准,1.5h,进行中\n"
        "2026-02-04 23:50,00:10,跨日待核,,\n"
        "2026-02-05 09:00,2026-02-06,缺结束时刻,,\n"
        "2026-02-06 09:00,2026-02-08 09:00,跨度过长,,\n"
        "2026-02-07,,负数,-20,\n"
        "2026-02-08,,范围,20~40,\n"
        "2026-02-09,,秒,40秒,\n",
        encoding="utf-8",
    )
    out = tmp / "time-out"
    run(["--input", str(source), "--out", str(out), "--year", "2026"])
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    timing = summary["time"]
    assert_true(timing["estimated_total_minutes"] == 650, "已知时长小计错误")
    assert_true(timing["explicit_minutes"] == 90 and timing["derived_minutes"] == 560, "时长来源错误")
    assert_true(timing["known_events"] == 3 and timing["unknown_events"] == 6, "时长覆盖错误")
    assert_true(summary["longest_event"]["minutes"] == 540, "不应静默截断为八小时")
    board = (out / "obsidian/年度回放看板.md").read_text(encoding="utf-8")
    assert_true(board.count("- [x]") == 1 and "- [x] **有跨日依据**" in board, "已完成记录未正确保留")


def main():
    if not REVIEW.is_file():
        print(f"找不到 {REVIEW}", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="year-review-smoke-") as raw:
        tmp = Path(raw)
        demo = test_demo(tmp)
        test_chinese_headers_and_injection(tmp)
        test_empty_year(tmp)
        test_replies_and_unknown_time(tmp)
        test_duration_sources(tmp)
    print("SMOKE OK")
    print(f"  demo: {demo['totals']['deduped']} events, {demo['time']['estimated_total_minutes']} minutes, "
          f"{len(demo['timeline'])} timeline items")
    print("  existing output preserved: OK")
    print("  chinese headers + BOM + injection: OK")
    print("  empty year: OK")
    print("  feedback + blank title + unknown time + kanban: OK")
    print("  explicit + derived + invalid durations: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
