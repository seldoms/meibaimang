# 生成好的演示报表（全部虚构数据）

下载仓库后用浏览器直接打开，无需安装任何东西：

| 文件 | 内容 | 生成方式 |
| --- | --- | --- |
| `wechat-report.html` | 微信摘录 → 月度消息报表（含覆盖缺口标注） | `messages.py --input demos/messages/wechat-excerpt.csv --demo` |
| `wechat-html-report.html` | WechatExporter HTML 导出 → 报表（手机备份批量导出路线） | `messages.py --input demos/messages/wechat-export.html --format wechat-html --demo` |
| `feishu-report.html` | 飞书两页 JSON → 报表（页间重叠已去重） | `messages.py --format feishu-json --demo` |
| `year-overview.html` | 年度回放手机三视图 | `skills/year-in-review/scripts/review.py` + `demo/events.csv` |
| `year-cards.html` | 竖屏分享卡 | 同上 |

完整命令见 [docs/wechat.md](../../docs/wechat.md)、[docs/feishu.md](../../docs/feishu.md)。所有数据虚构，报表内带 `虚构示例·` 标记。
