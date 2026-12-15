# 微信：从聊天到报表

## 先说清楚边界

个人微信**没有面向普通用户的全量消息开放 API**，但消息不是拿不到——你自己的手机备份里就有。两条路线，都从你本人动手开始：

1. **手动摘录**：只查一件事时最快，5 分钟出第一份报表（本文前半）；
2. **手机备份 + WechatExporter 批量导出**：要整月整年的量、做年度回放时用，全程官方备份功能 + 开源工具，导出的 HTML 一条命令进流水线（本文后半，Skill 见 [skills/wechat-export](../skills/wechat-export/SKILL.md)）。

## 为什么没有"一键采集"

你大概率搜到过"微信聊天记录导出神器"，这里把话说透，免得你踩坑：

- **微信官方不开放**：个人微信没有给普通用户的消息读取 API，任何"全自动实时采集"都要动客户端本体或本地数据库。
- **解密电脑微信数据库的工具有实际法律风险**：两个最流行的开源项目 PyWxDump 和 sjzar/chatlog 在 2025 年 10 月同日收到微信官方法律函件后删库下架，只留移除声明；另一项目 LC044/WeChatMsg（留痕）也已移除代码停止更新。这类工具靠读取进程内存拿数据库密钥，既碰账号安全红线，也已被权利方明确追究。本仓库不打包、不推荐、不依赖。
- **许可禁止再分发的读取器不能进公开仓库**：部分 Mac 端明文快照读取器的 LICENSE 明文禁止公开再分发和打包进技能合集。拿来路不明的副本还可能有法律与安全风险。
- **手机备份路线不一样**：备份是苹果官方功能，数据是你自己的；[WechatExporter](https://github.com/BlueMatthew/WechatExporter)（GPL-2.0，8k+ stars）只读你本机的备份文件，不碰微信进程、不取密钥、不联网。它是独立项目，本仓库不复制它的代码，只链接官方发布页，并把它导出的 HTML 格式解析进了流水线。

一句话：**能光明正大拿到的，我们做成了一条命令；拿不光明正大的，我们不碰，也劝你别碰。**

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

---

## 路线二：手机备份 + WechatExporter，批量导出

要整月整年的消息量（月度趋势、年度回放），手动摘录太累。走这条：

```
iPhone/iPad ──iTunes/Finder 备份（不加密）──▶ 电脑
        └─▶ WechatExporter 导出 HTML ─▶ messages.py --format wechat-html ─▶ 报表
```

### 1. 备份手机（不加密）

- **Mac**：Finder 选中设备 → 「将 iPhone 上所有的数据备份到此 Mac」→ **不勾「加密本地备份」** → 立即备份。
- **Windows**：iTunes → 设备摘要 → 备份到「本电脑」→ **不勾加密** → 立即备份。
- 已加密的先取消勾选再重新备份；Android 可先把聊天记录迁移到一台 iPhone/iPad 再备份。

### 2. WechatExporter 导出 HTML

从[官方 releases](https://github.com/BlueMatthew/WechatExporter/releases) 下载（**版本 ≥1.8.0.8**，旧版异步加载有丢消息 bug），运行后选备份目录，勾选会话，格式选 HTML。两个关键设置：

- 「选项」里加载方式选**「打开时一次性加载完成」**——选「滑动到底部加载更多」的话 HTML 只含首屏，流水线会检出告警；
- 定期归档可开**「增量导出」**，每次只导新消息，多批次 HTML 一起喂给流水线，重叠自动去重。

注意：工具靠解析备份里的数据文件工作，微信大版本更新可能改格式。先导一个小会话核对条数和时间，再批量导；导不出来退回手动摘录，别用来路不明的"破解版"。

### 3. 一条命令出报表

```bash
python3 -B tools/message-pipeline/messages.py \
  --input 导出目录/工作群A.html \
  --format wechat-html \
  --platform 微信 --identity 本人导出 \
  --coverage 2026-03:完整,2026-04:部分 \
  --out 报表-微信HTML
```

解析规则：右侧气泡=本人、左侧=他人；文本/图片/语音/视频/文件/名片/引用/撤回自动归类，语音图片正文留空不猜内容；12/24 小时制时间都认。备份是拍照式的——**最后一次备份之后的消息不在里面**，当月没备份到月底就登记「部分」。

虚构演示（结构仿 WechatExporter 真实导出，数据全虚构）：

```bash
python3 -B tools/message-pipeline/messages.py \
  --input demos/messages/wechat-export.html \
  --format wechat-html --platform 微信 --identity 本人导出 \
  --coverage 2026-03:完整,2026-04:部分 --demo --out /tmp/demo-wechat-html
```

生成好的成品见 [demos/output/wechat-html-report.html](../demos/output/wechat-html-report.html)。逐步引导（含每步确认点和排错）用 [skills/wechat-export](../skills/wechat-export/SKILL.md)。

### 脱敏提醒

报表本身只含计数与日期；但导出的 HTML 和 `messages.normalized.csv` 含聊天原文与真实姓名，**对外分享前先脱敏**。整条链路离线运行，没有任何一步需要把聊天内容传上网。
