# 微信：从聊天到报表

## 先说清楚边界

个人微信**没有面向普通用户的全量消息开放 API**。市面上的第三方数据库读取器许可各异（不少禁止再分发），且触碰账号安全红线，本仓库不打包、不推荐、不依赖。

可行路径只有两条，都从你本人动手开始：

1. **手动摘录**（推荐，5 分钟就能出第一份报表）；
2. 你自行取得授权的其他合规导出，整理成同一份 CSV 契约。

## 第一步：选一件事，不是一个群

按 `skills/wechat-prep` 的引导：先定「这份材料用来说明哪件事、给谁看」，再选会话和时段，只摘能还原事实的那几句。典型要摘的：

- 你发出去的文件名和那一版的内容说明；
- 对方的原话回执：「收到」「我拿它接了 8 笔」「能不能再改一版」；
- 你做的动作：改表、写说明、催办、交接。

「收到」和「试用」是两级证据，摘的时候别合并。

## 第二步：整理成 CSV

一行一条消息，UTF-8。最少两列：`timestamp`、`conversation`。推荐格式（支持中文表头）：

```csv
message_id,conversation,timestamp,sender_role,sender,kind,text
w1,工作群A,2026-03-02 09:14,self,本人,text,新版盘点表已发，表头加了两个必填项
w2,工作群A,2026-03-02 09:20,other,店长甲,text,收到
w3,工作群A,2026-03-05 18:02,other,店长甲,text,晚班拿它接了 8 笔
```

要点：

- 人名用代号（店长甲、同事乙），会话用代号（工作群A），先脱敏再进工具；
- `sender_role` 用 `self/other/bot/system`（或中文：本人/他人/机器人/系统）；
- 撤回的消息 `kind` 填 `recalled`，正文留空；语音没转写就留空，别猜内容；
- 时间照抄微信显示的即可，秒/毫秒时间戳、ISO 格式也都认；
- 完整字段契约见 [skills/message-pipeline/references/data-contract.md](../skills/message-pipeline/references/data-contract.md)。

## 第三步：一条命令出报表

```bash
python3 -B tools/message-pipeline/messages.py \
  --input 我的摘录.csv \
  --platform 微信 --identity 本人导出 \
  --coverage 2026-03:完整,2026-04:部分 \
  --out 报表-微信
```

- `--coverage` 由你按摘录范围登记：这个月摘全了才写「完整」，没登记的一律按「部分」处理，不参与环比。
- 输出目录必须是新目录，脚本拒绝覆盖。
- 打开 `报表-微信/report.html` 就是可视化报表；引用数字前先看 `reconciliation.json`。

不想动自己的数据？先跑虚构演示：

```bash
python3 -B tools/message-pipeline/messages.py \
  --input demos/messages/wechat-excerpt.csv \
  --coverage 2026-03:完整,2026-04:完整 --demo --out /tmp/demo-wechat
```

## 之后

拿 `report-data.txt` 交给 `skills/recap-bundle` 续做周报/述职，或按 `skills/wechat-recap` 梳理待回复与交付。多个来源要合看时走 `skills/multi-source-recap`，记住：分列，不相加。
