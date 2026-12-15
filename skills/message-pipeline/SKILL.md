---
name: message-pipeline
description: 把用户有权处理的微信手动摘录、合规导出或飞书消息 JSON 归一化成统一消息表，同源去重、区分身份与角色、登记覆盖，生成对账底稿和可离线打开的可视化报表。用于“把聊天记录变成报表”“消息导出怎么分析”“月度消息趋势”。不采集账号、不破解数据库、不跨平台合并计数。
metadata:
  version: "1.1.0"
---

# 消息 → 报表流水线

把已获准的消息材料变成可复核的报表：归一化 → 同源去重 → 覆盖对账 → 指标与发现 → 离线 HTML。脚本在仓库 `tools/message-pipeline/messages.py`，纯标准库，离线运行。本 Skill 只做导入分析，不负责采集；微信手动取材按 `wechat-prep`，微信手机备份批量导出按 `wechat-export`，飞书取材按 `feishu-prep`，飞书授权只读连接见 `tools/feishu-local/`。

## 边界

- 只读用户本次提供或明确授权的文件。不接活微信数据库，不取密钥，不承诺个人微信自动采集（无面向普通用户的全量消息开放 API）。
- 微信第三方明文快照读取器若许可禁止再分发，不得打包进公开仓库；本流水线只接收用户自行取得授权后的导出结果。
- 不同平台、不同身份（本人导出 / bot / user）的计数分开成列，绝不相加冒充“去重沟通量”。
- 覆盖是否“完整”由用户按导出范围登记（`--coverage`），未登记的月份一律记“部分”；缺失月不补零。
- 消息条数不折算工时、绩效或感情。撤回、系统消息、机器人消息单独计数，不混入本人发言。

## 输入格式

字段契约、别名和示例见 [references/data-contract.md](references/data-contract.md)。三种入口：

1. **CSV**（微信手动摘录、任意合规导出）：至少 `timestamp` 和 `conversation` 两列，支持中文表头与常见别名。角色用 `self/other/bot/system/unknown` 或对应中文。
2. **飞书 JSON**（`--format feishu-json`）：`im +chat-messages-list` / `im +messages-search` 等接口返回的 `data.items` 数组，可多页多文件。用 `--self-id` 传本人 open_id 区分本人/他人；`sender_type=app` 记机器人，无 sender 记系统，`deleted=true` 记撤回。
3. **WechatExporter HTML**（`--format wechat-html`）：本人手机备份经开源工具 [WechatExporter](https://github.com/BlueMatthew/WechatExporter) 导出的会话 HTML，可多会话多批次。右侧气泡=本人、左侧=他人；文本/图片/语音/视频/文件/名片/引用/撤回自动归类；12/24 小时制时间都认；系统通知无时间戳时保留待核、不计月度统计；检出「滚动加载更多」分页会告警。导出步骤见 `skills/wechat-export`。

## 运行

从仓库根目录执行，输出目录必须是新目录：

```bash
python3 -B tools/message-pipeline/messages.py \
  --input 摘录.csv \
  --platform 微信 --identity 本人导出 \
  --coverage 2026-03:完整,2026-04:部分 \
  --out 报表输出目录
```

飞书多页导出：

```bash
python3 -B tools/message-pipeline/messages.py \
  --input page1.json page2.json --format feishu-json \
  --platform 飞书 --identity bot --self-id ou_本人 \
  --coverage 2026-03:完整 --out 报表输出目录
```

虚构演示加 `--demo`，每行依据自动带 `虚构示例·` 前缀，与真实数据永不混用。随包演示：

```bash
python3 -B tools/message-pipeline/messages.py \
  --input demos/messages/wechat-excerpt.csv \
  --coverage 2026-03:完整,2026-04:完整 --demo --out /tmp/demo-wechat
python3 -B tools/message-pipeline/messages.py \
  --input demos/messages/wechat-export.html --format wechat-html \
  --platform 微信 --identity 本人导出 \
  --coverage 2026-03:完整,2026-04:部分 --demo --out /tmp/demo-wechat-html
python3 -B tools/message-pipeline/messages.py \
  --input demos/messages/feishu-page1.json demos/messages/feishu-page2.json \
  --format feishu-json --platform 飞书 --identity bot --self-id ou_demo_self \
  --coverage 2026-03:完整,2026-04:完整 --demo --out /tmp/demo-feishu
```

## 输出与核对

输出目录内四个文件：

| 文件 | 用途 |
| --- | --- |
| `messages.normalized.csv` | 归一化消息底稿，含来源行号，可回溯 |
| `reconciliation.json` | 对账底稿：输入行数、去重数、编号冲突、时间无效、逐月覆盖、待核问题 |
| `report-data.txt` | 标准数据块，可直接贴进 `skills/recap-bundle/assets/report.html` 换工具续做 |
| `report.html` | 已注入数据的离线报表，浏览器直接打开 |

交付前先核对 `reconciliation.json`：去重是否符合预期、冲突是否待核、覆盖登记是否属实。再打开 `report.html` 核对图表与缺口。脚本拒绝覆盖已存在的输出目录；同一来源同编号但内容不同的两条都保留并标记待核，不悄悄丢弃。

## 去重与对账规则

- 同来源＋同身份＋同会话＋同 `message_id`：内容一致按重复导出丢弃；内容不同保留两条并记冲突待核。
- 无编号时按 平台＋身份＋会话＋时间＋角色＋发言人＋类型＋正文 的指纹去重；同一人同一秒的两条不同消息都保留。
- 时间支持秒/毫秒时间戳、常见日期格式和 ISO 时区偏移；无时区按 `--tz`（默认 Asia/Shanghai）解释。解析失败的行单列待核，不猜时间。
- 发现只比较登记为“完整”的相邻月本人发言；基期为零只报差值。其余解读交给 `recap-bundle` 的分析规则。

## 验证

```bash
python3 -B tools/message-pipeline/smoke_test.py
```

离线测试覆盖：去重、编号冲突保留、撤回/系统/机器人分类、时间解析（含 12 小时制）、覆盖缺省为部分、拒绝覆盖输出、HTML 注入转义、虚构与真实标记、WechatExporter HTML 左右角色与媒体归类、异步分页告警。
