# 没白忙 · MeiBaiMang

![没白忙：给年底失忆的自己，留点物证。红领巾黑猫拖着箱子赶车。](media/cover.jpg)

每年十二月，我都能准时患上一种怪病。

上半年干了什么？忘了。下半年呢？忙。具体忙什么？**你等我翻一下聊天记录。**

翻着翻着，我做了「没白忙」。它从一句「我好像改过一张表」开始，顺着纸条、聊天、邮件和照片往回找。找到的东西，有些够写进述职，有些只想留给自己。还有一些，适合画成一只下了班又没完全下班的猫。

这里放做法和成品。**案例、人物和数字都是虚构的**，点开就能看，不用安装，也不用交出你的聊天记录。

但先说清楚：**这不是年度鸡汤生成器，是一套证据链工具包。** 17 个 Skill、3 个可运行工具、离线报表脚本全在仓库里。微信消息怎么批量拿到手（手机备份 → 开源导出 → 一条命令进流水线）、飞书消息怎么只读拉取，全都写了做法、给了工具。你拿到手，把自己的聊天记录喂进去，出来的不是彩虹屁，是一份带对账底稿、每个数字都能翻到出处的可视化报表。往下看第 05 节，五分钟跑通。

## 01　老板问你干了啥，别把群聊转给他

前三份只用三条记录：我的交班单、晚班的回执、运营的留言。到了年末，再翻出一张标错的配件图和一份没等到回音的初稿。

| 发给谁 | 第一句就得不一样 |
| :--- | :--- |
| 周报里的自己 | 这周，我把接班的人每次都要问的两个问题写进了表头。 |
| 明早接班的人 | 先看等仓库的那 2 笔。 |
| 店长 | 周五前得定一件事：早班也用新表吗？ |
| 年末的评审 | 我改了表，晚班用它接了 8 笔。回复顾客的是他们。 |

**[看三条记录和四份完整成稿](examples/work.md)**　·　[看 AI 怎么一笔写完了仓库还没干的活](examples/field-notes.md)

## 02　我只买了一张票，工作是怎么上来的？

<p align="center">
  <a href="media/01-ticket.jpg"><img width="24%" src="media/01-ticket.jpg" alt="出门只买了一张票，工作是怎么上来的？"></a>
  <a href="media/02-count.jpg"><img width="24%" src="media/02-count.jpg" alt="出差日均发出 48 条消息，非出差日 36 条。"></a>
  <a href="media/03-night.jpg"><img width="24%" src="media/03-night.jpg" alt="12 个出差日里有 7 天，晚上十点后我还发过消息。"></a>
  <a href="media/04-moon.jpg"><img width="24%" src="media/04-moon.jpg" alt="手机扣下，抬头看月亮。"></a>
</p>

同一份年度记录，做了三种剪法。报表留着分母，发朋友圈留一句话，短片里留了几秒钟，让猫安静地坐一会儿。

**[看年度数字图鉴](examples/year.md)**　·　**[下载 18 秒竖屏短片](media/after-hours.mp4?raw=true)**　·　**[翻四张图，读配文和分镜](examples/postcards.md)**

## 03　这一年，有没有一件事聊了很久？

按聊天条数算，是帮我装书柜的朋友。按月份摊开，我在三月、五月、七月和九月，找到了一棵辣椒。

**[我为什么删掉了年度聊天排行榜](examples/pepper.md)**　·　[不翻聊天，翻相册：鱼灯和月亮](examples/seasons.md)

## 04　你也可以从一句话开始

先别搜「年度总结」。搜一次你发出去的**文件名**，再往下翻几屏。

> 你发出去的那一版，后来有人用过吗？

人家说「收到」，就写「对方收到了」。说「拿它接了 8 笔」，才有了试用的证据。「能不能再改一版」也别删，那是你下一段工作的开头。至于翻不到的，先空着。十二月的你没义务替三月的你编故事。

[幕后手记：我为什么把做总结的顺序倒了过来](examples/field-notes.md)

## 05　拿去，自己跑一份

整条流水线长这样，每一段都能单独用：

```
提取                     清洗对账                 分析                可视化
──────                  ────────                ──────              ──────
微信：手动摘录成 CSV      同源去重、冲突待核        逐月计数、角色拆分    report.html
　或：手机备份→HTML 导出  坏时间单列、覆盖登记      只比完整月、证据分级  年度回放 + 分享卡
飞书：MCP 只读分页拉取    覆盖按导出范围登记        收到≠提交≠试用≠验收  周报/述职/简报
邮件/票据：按 Skill 导入  reconciliation.json      每个数字可回溯行号    离线打开，不上传
```

**不想装任何东西**：直接点开生成好的演示报表——[微信摘录版](demos/output/wechat-report.html) · [微信批量导出版](demos/output/wechat-html-report.html) · [飞书版](demos/output/feishu-report.html) · [年度回放](demos/output/year-overview.html) · [分享卡](demos/output/year-cards.html)（下载后浏览器打开，全是虚构数据）。

**五分钟跑通**（只要 Python 3，无第三方依赖，全程离线）：

```bash
git clone https://github.com/seldoms/meibaimang.git && cd meibaimang

# 微信演示：摘录 CSV → 报表
python3 -B tools/message-pipeline/messages.py \
  --input demos/messages/wechat-excerpt.csv \
  --coverage 2026-03:完整,2026-04:完整 --demo --out /tmp/demo-wechat

# 微信演示：WechatExporter HTML 导出 → 报表（批量导出路线）
python3 -B tools/message-pipeline/messages.py \
  --input demos/messages/wechat-export.html --format wechat-html \
  --platform 微信 --identity 本人导出 \
  --coverage 2026-03:完整,2026-04:部分 --demo --out /tmp/demo-wechat-html

# 飞书演示：两页 JSON（页间重叠自动去重）→ 报表
python3 -B tools/message-pipeline/messages.py \
  --input demos/messages/feishu-page1.json demos/messages/feishu-page2.json \
  --format feishu-json --platform 飞书 --identity bot --self-id ou_demo_self \
  --coverage 2026-03:完整,2026-04:完整 --demo --out /tmp/demo-feishu

# 年度回放演示：事件表 → 手机三视图 + 分享卡
python3 -B skills/year-in-review/scripts/review.py \
  --input skills/year-in-review/demo/events.csv \
  --notes skills/year-in-review/demo/notes.md \
  --year 2026 --name "虚构示例·我的 2026" --out /tmp/demo-year

# 离线验收（不联网、不碰真实数据）
python3 -B tools/message-pipeline/smoke_test.py
python3 -B skills/year-in-review/scripts/smoke_test.py
```

打开输出目录里的 `report.html` 就是报表。**引用任何数字之前，先看同目录的 `reconciliation.json`**——去重了几条、冲突几条、哪个月覆盖不全，全在里面。被领导追问「这数哪来的」，你能翻到来源文件和行号。

**换成你自己的数据**：

- 微信怎么摘、怎么用手机备份批量导出、为什么不走数据库解密 → [docs/wechat.md](docs/wechat.md)
- 飞书怎么授权、怎么分页拉消息、身份怎么分列 → [docs/feishu.md](docs/feishu.md)（网关在 [tools/feishu-local/](tools/feishu-local/README.md)，写操作须本人终端批准）
- 为什么这么设计、踩过哪些坑 → [docs/how-it-works.md](docs/how-it-works.md)
- 隐私立场（不采集账号、不破解数据库、数据不出本机）→ [docs/privacy.md](docs/privacy.md)

**Skill 怎么用**：把 `skills/` 里任意一个含 `SKILL.md` 的文件夹导入支持 Skill 的 AI 工具，或者直接抄各 Skill 里的启动提示词。不知道选哪个，看这张表：

| 你手里的东西 | 用这个 |
| --- | --- |
| 一句回忆，啥材料都没有 | `recap-bundle`（总入口，带你找数据） |
| 微信聊天片段 / 不知道摘哪几句 | `wechat-prep` → `wechat-recap` |
| 微信要整月整年的量 / 不想手抄 | `wechat-export`（手机备份 → HTML → 报表） |
| 飞书消息、任务、文档 | `feishu-prep` → `feishu-recap` |
| 导出的 CSV / JSON 想出报表 | `message-pipeline` |
| 纸质交班本、便签、照片 | `file-prep` |
| 邮箱、日历、车票短信 | `mail-travel-prep` → `travel-recap` |
| 零散笔记、会议纪要 | `notes-recap` |
| 好几个来源要合看 | `multi-source-recap` |
| 要发给别人，先脱敏 | `clean-recap` |
| 写年终述职 | `work-recap` |
| 给领导的一页纸 | `leader-brief` |
| 整个年度的回放和分享卡 | `year-in-review` |
| 已授权的只读 MCP 清单 | `local-recap-mcp` |

**能做**：消息归一化、同源去重、覆盖对账、月度趋势、年度回放、离线可视化、证据分级的成稿。
**不做**：采集账号、破解微信数据库、跨平台合并计数、把消息条数折算成绩效或感情、替你编没发生的事。

---

**祝你年末有话可写，今晚没话要回。**
