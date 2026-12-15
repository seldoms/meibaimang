# 消息数据契约

## 统一消息表（CSV 入口）

一行一条消息。UTF-8（可带 BOM），逗号分隔，含逗号或换行的单元格加双引号。至少需要 `timestamp` 与 `conversation`。

| 字段 | 必填 | 说明 | 常见别名 |
| --- | --- | --- | --- |
| `message_id` | 建议 | 稳定消息编号，同源去重的第一依据 | `msg_id`、`消息ID` |
| `platform` | 建议 | 来源平台代号，如 `微信`、`飞书`；可用 `--platform` 统一补 | `source`、`平台` |
| `identity` | 建议 | 读取身份：`本人导出` / `bot` / `user`；可用 `--identity` 补 | `身份` |
| `conversation` | 是 | 会话代号（脱敏），如 `工作群A`；单会话导出可用 `--conversation` 补 | `chat_id`、`会话`、`群名` |
| `timestamp` | 是 | 秒/毫秒 Unix 时间戳、`2026-03-02 09:14`、ISO 8601 均可 | `time`、`create_time`、`时间` |
| `sender_role` | 建议 | `self` / `other` / `bot` / `system` / `unknown` 或中文对应词；缺省 unknown | `role`、`角色` |
| `sender` | 否 | 发言人代号（脱敏），同一人沿用同一代号 | `发送人` |
| `kind` | 否 | `text` / `image` / `voice` / `file` / `video` / `card` / `system` / `recalled` / `other` | `type`、`消息类型` |
| `text` | 否 | 正文。语音未转写、附件未读时留空并在 extra 说明，不猜内容 | `content`、`内容` |
| `status` | 否 | `recalled` 等原样保留 | `状态` |
| `extra` | 否 | 补充说明，不参与去重 | — |

单元格内的 `|` 会被替换为 `、` 以兼容报表数据块；控制字符直接拒绝。

## 飞书 JSON 入口

接受 `{"data": {"items": [...]}}`、`{"items": [...]}` 或裸数组。每条消息识别：

- `message_id`、`chat_id`、`create_time`（毫秒时间戳）
- `sender.id` + `sender.sender_type`：`app` → bot；命中 `--self-id` → self；其余 user → other；无 sender → system
- `msg_type`：`text`/`post` → 文本（post 抽取 title 与正文段落）；`image`/`file`/`interactive` 等按类型归类，正文留空
- `deleted: true` → 撤回，正文清空

分页导出把每一页存成单独 JSON 一起传入；页间重叠消息按编号自动去重。`has_more=true` 却缺后续页时，覆盖只能登记“部分”。

## WechatExporter HTML 入口（--format wechat-html）

接受 [WechatExporter](https://github.com/BlueMatthew/WechatExporter)（GPL-2.0 独立项目，本仓库不打包）从本人手机备份导出的会话 HTML，可多文件传入。导出步骤见 `skills/wechat-export`。

- 会话名取自页头 `sname`；多会话各自保留，也可 `--conversation` 统一覆盖。
- `msgid` 作为消息编号（会话内稳定），多批次重叠自动去重。
- 右侧气泡（`right`）→ self，左侧（`left`）→ other；`chat-notice` → system。
- 类型映射：`1`→text、`3`→image、`34`→voice、`43`/`video`→video、`42`/`channels`→card、`47`/`48`→other、`10000`→system；`49` 按内容判定（引用回复→text、文件→file、链接红包→card）。语音/图片正文留空，不猜内容。
- 引用回复（refermsg）以「原消息」+ 换行 + 回复正文保留。
- 「撤回了一条消息 / recalled a message」→ recalled。
- 时间兼容 `2026-03-05 06:02:00 PM`（12 小时制）与 24 小时制；无时间戳的系统通知保留待核（`totals.undated_system`），不计入月度统计。
- 导出时加载方式须选「打开时一次性加载完成」；检出「滚动到底部加载更多」且页内藏有未渲染消息数组时，写入待核告警，覆盖只能登记“部分”。

## 输出

- `messages.normalized.csv`：上表字段 + `origin`（来源文件与行号），时间统一为带时区 ISO 8601。
- `reconciliation.json`：`totals`（input_rows / kept_rows / duplicates / id_conflicts / invalid_time / no_conversation）、`coverage_by_month`、`months`（逐月行数与有记录天数）、`problems`（待核清单，最多 200 条）。
- `report-data.txt`：`期间|来源|指标|数值|单位|覆盖|依据` 与 `发现|依据` 两张表，契约与 `recap-bundle` 完全一致。
- `report.html`：数据已注入的离线报表。

## 覆盖登记

`--coverage 2026-03:完整,2026-04:部分`。只有确认该月全范围取齐才登记“完整”；节选、断页、月中截止一律“部分”；未登记的月份自动记“部分”。“有记录天数”只是底稿里有消息的日期数，不代表导出覆盖了整个月。
