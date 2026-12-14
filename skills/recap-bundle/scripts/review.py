#!/usr/bin/env python3
"""把事件 CSV 汇总成年度回放：summary.json、手机报表、分享卡和 Obsidian 看板。

只使用 Python 标准库，不联网，不读取 CSV 与 notes 之外的任何文件。
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

SCHEMA_VERSION = 1
MAX_MINUTES = 24 * 60

FIELDS = [
    "date", "end", "category", "title", "detail", "people", "place",
    "source", "tags", "minutes", "status", "confidence",
]

ALIASES = {
    "date": ["date", "日期", "时间", "日期时间", "开始时间", "发生时间", "datetime", "day"],
    "end": ["end", "结束时间", "结束", "endtime", "end_time", "until"],
    "category": ["category", "分类", "类型", "类别", "场景", "type", "kind"],
    "title": ["title", "标题", "事项", "事件", "任务", "主题", "event", "task", "subject"],
    "detail": ["detail", "详情", "描述", "内容", "备注", "说明", "description", "notes", "note", "body"],
    "people": ["people", "人物", "参与人", "相关人", "联系人", "对方", "person", "participants", "with"],
    "place": ["place", "地点", "位置", "场所", "地址", "location", "where"],
    "source": ["source", "来源", "渠道", "数据来源", "channel", "from"],
    "tags": ["tags", "tag", "标签", "关键词", "关键字", "keywords"],
    "minutes": ["minutes", "分钟", "时长", "耗时", "时长分钟", "分钟数", "duration", "durationminutes", "mins"],
    "status": ["status", "状态", "进度", "state"],
    "confidence": ["confidence", "置信度", "把握", "certainty"],
}

CATEGORY_ALIASES = {
    "work": ["work", "job", "工作", "工作事项", "公家", "公事", "职业", "办公"],
    "life": ["life", "personal", "生活", "生活事项", "个人", "私事", "家庭", "健康", "休闲"],
    "agent": ["agent", "agent协作", "ai", "ai协作", "智能体", "自动化", "助手", "机器人", "协作"],
    "uncertain": ["uncertain", "unknown", "待归类", "不确定", "未知", "其他", "other"],
}

CATEGORY_WORDS = {
    "agent": [
        "agent", "智能体", "自动化", "脚本", "提示词", "prompt", "mcp", "skill", "技能",
        "模型", "机器人", "知识库", "检索", "数据管线", "工作流", "workflow", "rag",
        "向量库", "编码助手", "claude", "codex", "gpt",
    ],
    "work": [
        "工作", "项目", "客户", "会议", "交付", "汇报", "评审", "需求", "协调", "排期",
        "方案", "验收", "上线", "复盘", "财务", "合同", "面试", "培训", "出差", "加班",
        "团队", "产品", "运营", "测试", "预算", "季度", "指标", "kpi", "okr", "投标",
        "汇报", "例行", "值班", "巡检", "发布", "联调",
    ],
    "life": [
        "生活", "家庭", "家人", "父母", "孩子", "健康", "运动", "跑步", "徒步", "旅行",
        "海边", "医院", "体检", "休息", "假期", "朋友", "聚餐", "做饭", "看展", "散步",
        "独处", "睡眠", "周末", "生日", "婚礼", "游戏", "电影", "音乐", "阅读", "健身",
        "游泳", "骑行", "爬山", "露营", "约会",
    ],
}

STOPWORDS = {
    "项目", "工作", "会议", "今天", "明天", "昨天", "今年", "去年", "明年", "我们",
    "你们", "他们", "一个", "一些", "这个", "那个", "这些", "那些", "以及", "进行",
    "完成", "事情", "时间", "记录", "年度", "总结", "相关", "确认", "整理", "处理",
    "一下", "需要", "可以", "没有", "已经", "还是", "就是", "因为", "所以", "但是",
    "如果", "然后", "自己", "个人", "内容", "问题", "情况", "方面", "部分", "东西",
    "the", "and", "for", "with", "from", "this", "that", "you", "your", "year",
}

SELF_NAMES = {"我", "自己", "本人", "me", "myself", "self"}

DONE_WORDS = {"完成", "已完成", "已验收", "验收通过", "已关闭", "done", "finished", "closed", "complete", "completed"}
DOING_WORDS = {"进行中", "推进中", "在做", "开发中", "doing", "ongoing", "inprogress", "wip", "active"}

DATE_RE = re.compile(r"(\d{4})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})\s*日?")
TIME_RE = re.compile(r"(?:[ T]\s*)?(\d{1,2})\s*[:：]\s*(\d{2})(?:\s*[:：]\s*(\d{2}))?")
TIME_ONLY_RE = re.compile(r"^\s*(\d{1,2})\s*[:：]\s*(\d{2})(?:\s*[:：]\s*(\d{2}))?\s*$")
SPLIT_RE = re.compile(r"\s*[;；,，、|/]\s*")
CN_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
EN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#._-]{1,}")


def norm_header(value: str) -> str:
    value = (value or "").replace("\ufeff", "").strip().lower()
    return re.sub(r"[\s_\-（）()]+", "", value)


ALIAS_LOOKUP = {}
for canonical, names in ALIASES.items():
    for name in names:
        ALIAS_LOOKUP[norm_header(name)] = canonical


def parse_datetime(value, default_date=None):
    """解析常见中英文日期。返回 (datetime, has_time) 或 (None, False)。"""
    if value is None:
        return None, False
    text = str(value).replace("\ufeff", "").strip()
    if not text:
        return None, False

    # Excel 序列号
    if re.fullmatch(r"\d{5}(?:\.\d+)?", text):
        serial = float(text)
        if 20000 <= serial <= 80000:
            base = datetime(1899, 12, 30) + timedelta(days=serial)
            return base, serial % 1 > 0.0001

    # 只有时间，配合默认日期
    m_time_only = TIME_ONLY_RE.match(text)
    if m_time_only and default_date is not None:
        hour, minute, second = (int(x or 0) for x in m_time_only.groups())
        try:
            return default_date.replace(hour=hour, minute=minute, second=second), True
        except ValueError:
            return None, False

    m_date = DATE_RE.search(text)
    if not m_date:
        return None, False
    year, month, day = (int(x) for x in m_date.groups())
    m_time = TIME_RE.fullmatch(text[m_date.end():])
    hour = minute = second = 0
    has_time = False
    if m_time:
        hour, minute, second = (int(x or 0) for x in m_time.groups())
        has_time = True
    try:
        return datetime(year, month, day, hour, minute, second), has_time
    except ValueError:
        return None, False


def parse_minutes(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(小时|h(?:our)?s?|分钟|分|m(?:in(?:ute)?s?)?)?", text)
    if not match:
        return None
    number = float(match.group(1))
    if match.group(2) == "小时" or (match.group(2) or "").startswith("h"):
        number *= 60
    if not 0 < number <= MAX_MINUTES:
        return None
    return round(number) or None


def split_items(value):
    if value is None:
        return []
    text = str(value).strip()
    if not text:
        return []
    items = []
    seen = set()
    for part in SPLIT_RE.split(text):
        item = part.strip().strip("#").strip()
        if not item:
            continue
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            items.append(item)
    return items


def normalize_category(raw, title, detail, tags):
    value = re.sub(r"\s+", "", (raw or "").strip().lower())
    for canonical, names in CATEGORY_ALIASES.items():
        if value in names:
            return canonical
    text = " ".join([raw or "", title or "", detail or "", " ".join(tags or [])]).lower()
    scores = {}
    for category, words in CATEGORY_WORDS.items():
        score = 0
        for word in words:
            if word in text:
                score += 1
        scores[category] = score
    best = max(scores.values()) if scores else 0
    if best <= 0:
        return "uncertain"
    winners = [key for key, score in scores.items() if score == best]
    return winners[0] if len(winners) == 1 else "uncertain"


def read_rows(path: Path):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV 没有表头")
        mapping = {}
        for original in reader.fieldnames:
            canonical = ALIAS_LOOKUP.get(norm_header(original))
            if canonical and canonical not in mapping:
                mapping[original] = canonical
        if "date" not in mapping.values() or "title" not in mapping.values():
            raise ValueError("CSV 至少需要 date/日期 和 title/标题 两列")
        rows = []
        for raw in reader:
            item = {}
            for original, value in raw.items():
                canonical = mapping.get(original)
                if canonical:
                    item[canonical] = (value or "").strip()
            rows.append(item)
        return rows


def load_events(rows, year: int):
    events = []
    seen = set()
    duplicates = 0
    invalid = 0
    out_of_year = 0

    for row in rows:
        start, has_time = parse_datetime(row.get("date"))
        if start is None:
            invalid += 1
            continue
        if start.year != year:
            out_of_year += 1
            continue
        title = (row.get("title") or "").strip()
        if not title:
            invalid += 1
            continue
        detail = (row.get("detail") or "").strip()
        tags = split_items(row.get("tags"))
        people = [p for p in split_items(row.get("people")) if p]
        place = (row.get("place") or "").strip()
        source = (row.get("source") or "").strip() or "未标注"
        category = normalize_category(row.get("category"), title, detail, tags)
        confidence = (row.get("confidence") or "").strip().lower() or "medium"

        minutes = parse_minutes(row.get("minutes"))
        minutes_source = "explicit" if minutes else "unknown"
        end_text = (row.get("end") or "").strip()
        if minutes is None and has_time and end_text:
            end, end_has_time = parse_datetime(end_text, default_date=start)
            if end_has_time and timedelta(minutes=1) <= end - start <= timedelta(minutes=MAX_MINUTES):
                minutes = int((end - start).total_seconds() // 60)
                minutes_source = "derived"

        dedupe_key = tuple(str(row.get(field) or "").strip() for field in FIELDS)
        if dedupe_key in seen:
            duplicates += 1
            continue
        seen.add(dedupe_key)

        hour = start.hour if has_time else None
        if hour is None:
            daypart = "unknown"
        elif 5 <= hour < 11:
            daypart = "morning"
        elif 11 <= hour < 17:
            daypart = "afternoon"
        elif 17 <= hour < 22:
            daypart = "evening"
        else:
            daypart = "night"

        events.append({
            "date": start.strftime("%Y-%m-%d"),
            "datetime": start.strftime("%Y-%m-%d %H:%M"),
            "month": start.strftime("%Y-%m"),
            "time": start.strftime("%H:%M") if has_time else "",
            "weekday": start.weekday(),
            "category": category,
            "title": title,
            "detail": detail,
            "people": people,
            "place": place,
            "source": source,
            "tags": tags,
            "minutes": minutes,
            "minutes_source": minutes_source,
            "status": (row.get("status") or "").strip(),
            "confidence": confidence,
            "daypart": daypart,
        })

    events.sort(key=lambda e: (e["date"], e["time"]))
    return events, {
        "duplicates": duplicates,
        "invalid": invalid,
        "out_of_year": out_of_year,
    }


def aggregate_people(events):
    data = {}
    for event in events:
        for person in event["people"]:
            if person.casefold() in SELF_NAMES:
                continue
            item = data.setdefault(person, {"name": person, "count": 0, "minutes": 0})
            item["count"] += 1
            item["minutes"] += event["minutes"] or 0
    return sorted(data.values(), key=lambda x: (-x["count"], -x["minutes"], x["name"]))


def aggregate_places(events):
    data = {}
    for event in events:
        place = event["place"]
        if not place:
            continue
        item = data.setdefault(place, {"name": place, "count": 0, "minutes": 0})
        item["count"] += 1
        item["minutes"] += event["minutes"] or 0
    return sorted(data.values(), key=lambda x: (-x["count"], -x["minutes"], x["name"]))


def build_keywords(events):
    tag_counts = Counter()
    title_counts = Counter()
    for event in events:
        for tag in event["tags"]:
            tag = tag.strip()
            if len(tag) >= 2 and tag.casefold() not in STOPWORDS:
                tag_counts[tag] += 1
        for run in CN_RUN_RE.findall(event["title"]):
            for size in (4, 3, 2):
                for idx in range(0, len(run) - size + 1):
                    gram = run[idx:idx + size]
                    if gram not in STOPWORDS:
                        title_counts[gram] += 1
        for word in EN_WORD_RE.findall(event["title"]):
            word = word.lower().strip("._-")
            if len(word) >= 2 and word not in STOPWORDS:
                title_counts[word] += 1

    keywords = []
    for word, count in tag_counts.items():
        if count >= 1:
            keywords.append({"word": word, "count": count, "origin": "tag"})
    keywords.sort(key=lambda x: (-x["count"], -len(x["word"]), x["word"]))

    if len(keywords) < 6:
        candidates = []
        for word, count in title_counts.items():
            if count >= 2:
                candidates.append({"word": word, "count": count, "origin": "title"})
        candidates.sort(key=lambda x: (-(x["count"] * 10 + len(x["word"])), -len(x["word"]), x["word"]))
        picked = [item["word"] for item in keywords]
        for item in candidates:
            if len(keywords) >= 8:
                break
            if any(item["word"] in existing for existing in picked):
                continue
            keywords.append(item)
            picked.append(item["word"])

    keywords = keywords[:8]
    has_tags = bool(tag_counts)
    has_title = any(item["origin"] == "title" for item in keywords)
    if has_tags and has_title:
        method = "tags+title"
    elif has_tags:
        method = "tags"
    elif has_title:
        method = "title"
    else:
        method = "none"
    return keywords, method


def summarize(events, rows_count, meta, year, display_name, notes_info):
    months = []
    month_map = {}
    for idx in range(1, 13):
        key = f"{year}-{idx:02d}"
        item = {"month": key, "label": f"{idx} 月", "events": 0, "minutes": 0}
        months.append(item)
        month_map[key] = item

    categories = {key: {"events": 0, "minutes": 0} for key in ("work", "life", "agent", "uncertain")}
    sources = {}
    dayparts = {key: {"events": 0, "minutes": 0} for key in ("morning", "afternoon", "evening", "night", "unknown")}
    week_parts = {"weekday": {"events": 0, "minutes": 0}, "weekend": {"events": 0, "minutes": 0}}
    day_map = {}

    for event in events:
        minutes = event["minutes"] or 0
        month = month_map[event["month"]]
        month["events"] += 1
        month["minutes"] += minutes

        category = categories[event["category"]]
        category["events"] += 1
        category["minutes"] += minutes

        src = sources.setdefault(event["source"], {"name": event["source"], "events": 0, "minutes": 0, "start": event["date"], "end": event["date"]})
        src["events"] += 1
        src["minutes"] += minutes
        src["start"] = min(src["start"], event["date"])
        src["end"] = max(src["end"], event["date"])

        day = dayparts[event["daypart"]]
        day["events"] += 1
        day["minutes"] += minutes

        bucket = week_parts["weekend" if event["weekday"] >= 5 else "weekday"]
        bucket["events"] += 1
        bucket["minutes"] += minutes

        d = day_map.setdefault(event["date"], {"events": 0, "minutes": 0})
        d["events"] += 1
        d["minutes"] += minutes

    timed = [event for event in events if event["minutes"] is not None]
    total_minutes = sum(event["minutes"] for event in timed)
    explicit_minutes = sum(e["minutes"] for e in events if e["minutes_source"] == "explicit")
    derived_minutes = sum(e["minutes"] for e in events if e["minutes_source"] == "derived")
    unknown = len(events) - len(timed)
    explicit_events = sum(1 for e in events if e["minutes_source"] == "explicit")
    derived_events = sum(1 for e in events if e["minutes_source"] == "derived")
    active_days = len({e["date"] for e in events})
    people = aggregate_people(events)
    places = aggregate_places(events)
    keywords, keyword_method = build_keywords(events)
    missing_months = [m["month"] for m in months if m["events"] == 0]
    def peak_key(bucket):
        return bucket["events"] if unknown else bucket["minutes"]

    peak_month = max(months, key=peak_key)

    start = min(e["date"] for e in events) if events else ""
    end = max(e["date"] for e in events) if events else ""
    span_days = 0
    if start and end:
        span_days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1

    busiest_date, busiest = "", {"events": 0, "minutes": 0}
    if day_map:
        busiest_date, busiest = max(day_map.items(), key=lambda item: peak_key(item[1]))

    longest = max(timed, key=lambda event: event["minutes"], default={})
    top_events = sorted(events, key=lambda event: -(event["minutes"] or 0))[:8]
    professional = [e for e in events if e["category"] in ("work", "agent")]
    top_work_events = sorted(professional, key=lambda event: -(event["minutes"] or 0))[:8]
    work_people = aggregate_people(professional)
    work_places = aggregate_places(professional)
    work_sources = {}
    for event in professional:
        src = work_sources.setdefault(
            event["source"],
            {"name": event["source"], "events": 0, "minutes": 0, "start": event["date"], "end": event["date"]},
        )
        src["events"] += 1
        src["minutes"] += event["minutes"] or 0
        src["start"] = min(src["start"], event["date"])
        src["end"] = max(src["end"], event["date"])

    timeline = []
    for month in months:
        bucket = [e for e in events if e["month"] == month["month"]]
        if not bucket:
            continue
        bucket.sort(key=lambda event: -(event["minutes"] or 0))
        picked = bucket[:2]
        picked.sort(key=lambda e: (e["date"], e["time"]))
        for event in picked:
            timeline.append({
                "month": month["month"],
                "label": month["label"],
                "event": event["title"],
                "source": event["source"],
                "status": event["status"],
                "people": event["people"],
                "place": event["place"],
                "category": event["category"],
                "minutes": event["minutes"],
                "date": event["date"],
            })

    caveats = []
    if meta["out_of_year"]:
        caveats.append(f"有 {meta['out_of_year']} 条记录不在 {year} 年，已跳过。")
    if meta["invalid"]:
        caveats.append(f"有 {meta['invalid']} 条记录日期无法识别或缺少标题，已跳过。")
    if meta["duplicates"]:
        caveats.append(f"按全部事件字段去重，移除 {meta['duplicates']} 条相同记录。")
    caveats.append("同题的不同来源、反馈或状态分别保留。条数是记录数，不能直接当作独立成果数。")
    if missing_months:
        caveats.append(f"缺少 {len(missing_months)} 个月的记录（{'、'.join(m.replace('-', '.') for m in missing_months)}），全年结论只覆盖有记录的部分。")
    if unknown:
        caveats.append(f"有 {unknown} 条记录时长未知，只计条数。时长只汇总有依据的部分，空白不表示没有投入。")
    if derived_events:
        caveats.append(f"有 {derived_events} 条记录由明确的起止时刻计算时长。")
    uncertain_count = categories["uncertain"]["events"]
    if uncertain_count:
        caveats.append(f"有 {uncertain_count} 条事件无法可靠归类，保留在“待归类”，没有强行塞进工作或生活。")
    if len(sources) <= 1:
        caveats.append("数据只来自 1 个来源，人物、地点和时长可能有系统性偏差。")
    if not people:
        caveats.append("没有记录到人物，人物线索为空。")
    if keyword_method in ("title", "tags+title"):
        caveats.append("关键词包含标题词频结果，只是线索，不是经过语义模型确认的年度关键词。")
    if notes_info.get("provided"):
        caveats.append("notes/补充材料只用于人工叙事，不参与数字统计。")
    caveats.append("所有时长均为记录口径，不等于工时、绩效或真实在场时间。")

    summary = {
        "schema_version": SCHEMA_VERSION,
        "year": year,
        "display_name": display_name,
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "range": {
            "start": start,
            "end": end,
            "days": span_days,
            "days_with_records": active_days,
        },
        "totals": {
            "input_rows": rows_count,
            "events": len(events) + meta["duplicates"],
            "deduped": len(events),
            "duplicates": meta["duplicates"],
            "active_days": active_days,
            "sources": len(sources),
            "people": len(people),
            "places": len(places),
        },
        "months": months,
        "categories": categories,
        "time": {
            "estimated_total_minutes": total_minutes,
            "explicit_minutes": explicit_minutes,
            "derived_minutes": derived_minutes,
            "explicit_events": explicit_events,
            "derived_events": derived_events,
            "defaulted_events": 0,
            "unknown_events": unknown,
            "known_events": len(timed),
            "declared_ratio": round(explicit_minutes / total_minutes, 4) if total_minutes else 0,
            "average_minutes_per_active_day": round(total_minutes / active_days, 1) if active_days and not unknown else None,
            "method": "只合计明确分钟数或可靠的起止时间差（1 至 1440 分钟），未知时长不补值。重叠记录可能重复计时。",
        },
        "peak_month": {
            "month": peak_month["month"] if events else "",
            "label": peak_month["label"] if events else "",
            "events": peak_month["events"] if events else 0,
            "minutes": peak_month["minutes"] if events else 0,
        },
        "busiest_day": {
            "date": busiest_date,
            "events": busiest["events"],
            "minutes": busiest["minutes"],
        },
        "longest_event": {
            "date": longest.get("date", ""),
            "title": longest.get("title", ""),
            "category": longest.get("category", "uncertain"),
            "minutes": longest.get("minutes", 0),
            "people": longest.get("people", []),
            "place": longest.get("place", ""),
            "minutes_source": longest.get("minutes_source", "unknown"),
        } if longest else {},
        "top_people": people[:10],
        "top_places": places[:10],
        "keywords": keywords,
        "keyword_method": keyword_method,
        "top_events": [
            {
                "date": e["date"],
                "title": e["title"],
                "source": e["source"],
                "status": e["status"],
                "category": e["category"],
                "minutes": e["minutes"],
                "minutes_source": e["minutes_source"],
                "people": e["people"],
                "place": e["place"],
            }
            for e in top_events
        ],
        "top_work_events": [
            {
                "date": e["date"],
                "title": e["title"],
                "source": e["source"],
                "status": e["status"],
                "category": e["category"],
                "minutes": e["minutes"],
                "minutes_source": e["minutes_source"],
                "people": e["people"],
                "place": e["place"],
            }
            for e in top_work_events
        ],
        "work_people": work_people[:10],
        "work_places": work_places[:10],
        "work_sources": sorted(work_sources.values(), key=lambda x: (-x["events"], -x["minutes"], x["name"])),
        "timeline": timeline,
        "sources": sorted(sources.values(), key=lambda x: (-x["events"], -x["minutes"], x["name"])),
        "dayparts": dayparts,
        "weekday_weekend": week_parts,
        "coverage": {
            "missing_months": missing_months,
            "months_with_records": 12 - len(missing_months),
            "out_of_year_rows": meta["out_of_year"],
            "invalid_rows": meta["invalid"],
            "duplicate_rows": meta["duplicates"],
            "notes": notes_info,
        },
        "caveats": caveats,
    }
    return summary


def md_escape(value):
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()


def hours_text(minutes):
    if not minutes:
        return "时长未知"
    return f"{minutes} 分钟" if minutes < 60 else f"{minutes / 60:.1f} 小时"


def render_obsidian_note(summary, notes_name=""):
    year = summary["year"]
    totals = summary["totals"]
    cats = summary["categories"]
    time = summary["time"]
    known = time["known_events"]
    peak = summary["peak_month"]
    peak_label = "记录最多月份" if time["unknown_events"] else "时长最多月份"
    lines = [
        "---",
        "tags:",
        "  - 年度回放",
        "  - 年度总结",
        f"year: {year}",
        f"generated: {summary['generated_at']}",
        "---",
        "",
        f"# {year} 年度回放",
        "",
        "> [!info] 口径",
        f"> 这是记录口径，不是工时、绩效或真实在场时间。共 {totals['deduped']} 条去重事件，覆盖 {totals['active_days']} 天、{totals['sources']} 个来源。",
        "",
        "## 一句话",
        f"{year} 年共 **{totals['deduped']}** 条可定位记录，其中 **{known}** 条时长可核对。",
        "",
        "## 关键数字",
        "",
        "| 指标 | 数值 |",
        "| --- | --- |",
        f"| 去重后事件 | {totals['deduped']} 条 |",
        f"| 有记录天数 | {totals['active_days']} 天 |",
        f"| 已知时长小计 | {hours_text(time['estimated_total_minutes'])} |",
        f"| 未知时长 | {time['unknown_events']} 条 |",
        f"| 人物 / 地点 | {totals['people']} 人 / {totals['places']} 处 |",
        f"| {peak_label} | {peak['label'] or '—'}（{peak['events']} 条） |",
        "",
        "## 十二个月",
        "",
        "| 月份 | 记录 | 已知时长小计 |",
        "| --- | ---: | ---: |",
    ]
    for month in summary["months"]:
        if month["events"]:
            lines.append(f"| {month['label']} | {month['events']} | {hours_text(month['minutes'])} |")
        else:
            lines.append(f"| {month['label']}（缺） | — | — |")

    lines += ["", "## 分类", ""]
    for key, label in (("work", "工作"), ("life", "生活"), ("agent", "Agent 协作"), ("uncertain", "待归类")):
        item = cats[key]
        lines.append(f"- **{label}**：{item['events']} 条，{hours_text(item['minutes'])}")

    lines += ["", "## 反复出现的人", ""]
    if summary["top_people"]:
        for person in summary["top_people"][:8]:
            lines.append(f"- {md_escape(person['name'])}：{person['count']} 次，{hours_text(person['minutes'])}")
    else:
        lines.append("- 没有记录到人物。")

    lines += ["", "## 反复出现的地点", ""]
    if summary["top_places"]:
        for place in summary["top_places"][:8]:
            lines.append(f"- {md_escape(place['name'])}：{place['count']} 次，{hours_text(place['minutes'])}")
    else:
        lines.append("- 没有记录到地点。")

    lines += ["", "## 关键词线索", ""]
    if summary["keywords"]:
        method = {"tags": "标签", "tags+title": "标签 + 标题词频", "title": "标题词频（只是线索）"}.get(summary["keyword_method"], "线索")
        lines.append(f"来源：{method}。")
        lines.append("")
        lines.append("　".join(f"`{k['word']}` ×{k['count']}" for k in summary["keywords"]))
    else:
        lines.append("- 还没有足够的标签或标题线索。")

    lines += ["", "## 事件摘录（已知时长优先）", ""]
    if summary["top_events"]:
        for event in summary["top_events"][:8]:
            lines.append(f"- **{md_escape(event['title'])}** · {event['date']} · {md_escape(event['source'])} · {md_escape(event['status']) or '状态待核'} · {hours_text(event['minutes'])}")
    else:
        lines.append("- 还没有事件。")

    lines += ["", "## 口径与缺口", ""]
    for caveat in summary["caveats"]:
        lines.append(f"- {caveat}")

    lines += ["", "## 相关", "", "- [[年度回放看板]]"]
    if notes_name:
        lines.append(f"- 补充材料：`{notes_name}`")
    lines += ["", "<!-- 由 year-in-review 技能本机生成；发布前请人工检查隐私信息。 -->", ""]
    return "\n".join(lines)


def render_kanban(summary, events):
    columns = {"pending": [], "doing": [], "done": []}
    ordered = sorted(events, key=lambda e: (e["date"], e.get("time", "")), reverse=True)[:40]
    for event in ordered:
        status_text = re.sub(r"\s+", "", event.get("status", "").casefold())
        if status_text in DONE_WORDS:
            columns["done"].append(event)
        elif status_text in DOING_WORDS:
            columns["doing"].append(event)
        else:
            columns["pending"].append(event)

    def card(event, done=False):
        mark = "x" if done else " "
        people = "、".join(event.get("people") or [])
        meta = " · ".join(md_escape(value) for value in (event["date"], event["source"], event["status"], people, event["place"]) if value)
        return f"- [{mark}] **{md_escape(event['title'])}**（{hours_text(event['minutes'])}）\n  - {meta}"

    lines = ["---", "kanban-plugin: board", "---", "", "## 待确认", ""]
    lines += [card(e) for e in columns["pending"]] or ["暂无待确认记录。"]
    lines += ["", "## 进行中", ""]
    lines += [card(e) for e in columns["doing"]] or ["暂无明确进行中的记录。"]
    lines += ["", "## 已完成", ""]
    lines += [card(e, done=True) for e in columns["done"]] or ["暂无明确完成记录。"]
    lines += [
        "",
        "## 明年候选",
        "",
        "- [ ] 从年度回放里挑一件明年要继续的事",
        "- [ ] 从“待归类”里挑一件决定要不要继续投入的事",
        "",
        "%% 按最近 40 条记录各自的状态归类，历史节点不代表事项最终状态。 %%",
        "",
    ]
    return "\n".join(lines)


def card_summary(summary, share_name=""):
    """分享卡只保留数字，去掉姓名、地点、原词标签、事件标题与来源名称。"""
    safe = json.loads(json.dumps(summary, ensure_ascii=False))
    safe["display_name"] = (share_name or f"我的 {summary['year']}").strip()
    safe["privacy"] = {
        "redacted": True,
        "note": "分享卡默认隐藏姓名、地点、事件标题、来源名称与关键词原词。",
    }
    safe["highlights"] = {
        "top_person_count": summary["top_people"][0]["count"] if summary["top_people"] else 0,
        "top_person_minutes": summary["top_people"][0]["minutes"] if summary["top_people"] else 0,
        "top_place_count": summary["top_places"][0]["count"] if summary["top_places"] else 0,
        "top_place_minutes": summary["top_places"][0]["minutes"] if summary["top_places"] else 0,
        "longest_label": "一件持续最久的事" if summary.get("longest_event") else "",
    }
    safe["keyword_count"] = len(summary.get("keywords") or [])
    # 封面、记录规模、时长、生活工作、Agent、峰值月、最忙日 = 7；
    # 深夜、周末、来源、覆盖、收入、收束 = 6；人物/地点/关键词/最长事件按是否有数据各加 1。
    safe["card_pages"] = 13 + sum(bool(x) for x in (
        summary.get("top_people"),
        summary.get("top_places"),
        summary.get("keywords"),
        summary.get("longest_event"),
    ))
    safe.pop("top_people", None)
    safe.pop("top_places", None)
    safe.pop("top_events", None)
    safe.pop("top_work_events", None)
    safe.pop("work_people", None)
    safe.pop("work_places", None)
    safe.pop("work_sources", None)
    safe.pop("timeline", None)
    safe.pop("sources", None)
    safe.pop("keywords", None)
    safe.pop("keyword_method", None)
    safe["longest_event"] = {
        key: value
        for key, value in (summary.get("longest_event") or {}).items()
        if key in {"date", "category", "minutes", "minutes_source"}
    }
    safe["coverage"].pop("notes", None)
    safe["coverage"]["notes"] = {"provided": bool(summary["coverage"].get("notes", {}).get("provided")), "redacted": True}
    return safe


def inject(template: str, summary, title: str) -> str:
    payload = json.dumps(summary, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    if "__SUMMARY_JSON__" not in template:
        raise ValueError("模板缺少 __SUMMARY_JSON__ 占位符")
    return template.replace("__SUMMARY_JSON__", payload).replace("__TITLE__", title)


def write_outputs(summary, out_dir: Path, events, share_name=""):
    try:
        out_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise ValueError("输出目录已存在。请用 --out 指定一个新目录，原文件已保留。") from exc
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    skill_root = Path(__file__).resolve().parent.parent
    assets = skill_root / "assets"
    overview_title = html.escape(f"{summary['display_name']} · 年度回放")
    cards_title = html.escape(f"{summary['year']} 年度回放 · 分享卡")
    for template_name, payload, title in (
        ("overview-template.html", summary, overview_title),
        ("cards-template.html", card_summary(summary, share_name), cards_title),
    ):
        template = (assets / template_name).read_text(encoding="utf-8")
        rendered = inject(template, payload, title)
        target = out_dir / ("overview.html" if template_name.startswith("overview") else "cards.html")
        target.write_text(rendered, encoding="utf-8")

    obsidian_dir = out_dir / "obsidian"
    obsidian_dir.mkdir(exist_ok=True)
    note_name = summary["coverage"]["notes"].get("name", "")
    (obsidian_dir / f"年度回放 {summary['year']}.md").write_text(
        render_obsidian_note(summary, note_name), encoding="utf-8"
    )
    (obsidian_dir / "年度回放看板.md").write_text(render_kanban(summary, events), encoding="utf-8")


def notes_info(path):
    if not path:
        return {"provided": False}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        print(f"[警告] 读不到 notes 文件，已忽略：{exc}", file=sys.stderr)
        return {"provided": False}
    headings = [line.lstrip("#").strip() for line in text.splitlines() if line.startswith("#")]
    return {
        "provided": True,
        "name": path.name,
        "chars": len(text),
        "headings": headings[:12],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="把事件 CSV 汇总成年度回放")
    parser.add_argument("--input", required=True, help="事件 CSV 路径")
    parser.add_argument("--notes", help="补充材料 Markdown，可选")
    parser.add_argument("--out", default="out", help="尚未创建的输出目录，默认 out")
    parser.add_argument("--year", type=int, default=date.today().year, help="统计年份，默认今年")
    parser.add_argument("--name", help="显示名称，默认“我的 <年份>”")
    parser.add_argument("--share-name", help="分享卡显示的昵称，默认“我的 <年份>”")
    parser.add_argument("--quiet", action="store_true", help="少打印")
    args = parser.parse_args(argv)

    input_path = Path(args.input).expanduser()
    if not input_path.is_file():
        print(f"找不到输入文件：{input_path}", file=sys.stderr)
        return 2

    try:
        rows = read_rows(input_path)
    except (OSError, ValueError, csv.Error) as exc:
        print(f"读取 CSV 失败：{exc}", file=sys.stderr)
        return 2

    events, meta = load_events(rows, args.year)
    if not events:
        print(f"{args.year} 年没有可用事件。检查日期、年份和标题。仅有汇总数时请直接在对话出表。", file=sys.stderr)
        return 1

    display_name = (args.name or f"我的 {args.year}").strip()
    summary = summarize(
        events=events,
        rows_count=len(rows),
        meta=meta,
        year=args.year,
        display_name=display_name,
        notes_info=notes_info(Path(args.notes).expanduser() if args.notes else None),
    )
    out_dir = Path(args.out).expanduser()
    try:
        write_outputs(summary, out_dir, events, share_name=args.share_name or "")
    except (OSError, ValueError) as exc:
        print(f"生成失败：{exc}", file=sys.stderr)
        return 2

    if not args.quiet:
        print(f"已生成：{summary['totals']['deduped']} 条去重事件（重复 {meta['duplicates']}，越界 {meta['out_of_year']}，无效 {meta['invalid']}）")
        print(f"输出目录：{out_dir}")
        print("  summary.json")
        print("  overview.html")
        print("  cards.html")
        print(f"  obsidian/年度回放 {args.year}.md")
        print("  obsidian/年度回放看板.md")
        if summary["coverage"]["missing_months"]:
            print(f"缺月：{', '.join(summary['coverage']['missing_months'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
