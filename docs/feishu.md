# 飞书：授权只读拉取 → JSON → 报表

飞书有正经的开放接口，这条路可以自动化，但每一步都卡在授权上——这是特性，不是缺陷。

## 第一步：起本机 MCP 网关

按 [tools/feishu-local/README.md](../tools/feishu-local/README.md) 安装：

```bash
npm install -g --prefix ~/.local @larksuite/cli   # 飞书官方 CLI，认证由它管理
cd tools/feishu-local && uv sync --locked          # Python 3.12，锁定依赖
```

把 `server.py serve` 注册进你的 MCP 客户端。默认只允许 **bot** 身份；要用本人（user）身份，须本人显式加 `--allow-user`，服务不会隐式切换。写操作一律走 prepare → 本人终端 approve → apply，15 分钟过期、一次性消费——**拉消息全程只读，用不到这条链**。

## 第二步：找会话、拉消息

在 MCP 客户端里让模型按这个顺序调工具（也可以人肉照着调）：

1. `feishu_status` —— 确认认证可用；实际权限以调用返回的 `missing_scopes` 为准。
2. `feishu_find`，query 填「聊天」或「搜索消息」—— 找到目标操作。
3. `feishu_describe` —— 核对参数。常用的三个：
   - `im +chat-list` / `im +chat-search`：找到目标群的 `chat_id`；
   - `im +chat-messages-list`：按 `chat-id` + `start`/`end`（时间范围）+ `page-size`/`page-token` 分页拉取；
   - `im +messages-search`：按关键词/发言人全局搜。
4. `feishu_read` 逐页执行，**把每一页的返回 JSON 存成单独文件**（`page1.json`、`page2.json`…）。返回里 `has_more=true` 就带 `page_token` 取下一页；没取完的时段，覆盖只能登记「部分」。

页间重叠不用管，下一步按消息编号自动去重。

## 第三步：JSON 直接进流水线

```bash
python3 -B tools/message-pipeline/messages.py \
  --input page1.json page2.json page3.json \
  --format feishu-json \
  --platform 飞书 --identity bot --self-id ou_你的open_id \
  --coverage 2026-03:完整,2026-04:部分 \
  --out 报表-飞书
```

解析规则：

- `sender.id` 命中 `--self-id` → 本人；其余 user → 他人；`sender_type=app` → 机器人；无 sender → 系统消息；
- `deleted=true` → 撤回，正文清空；
- `msg_type=post` 抽取标题和正文段落；图片/文件按类型计数，正文留空不猜。

`--self-id` 不知道填什么？先拉一页，从自己发的那条消息里抄 `sender.id`。

虚构演示（不需要任何授权）：

```bash
python3 -B tools/message-pipeline/messages.py \
  --input demos/messages/feishu-page1.json demos/messages/feishu-page2.json \
  --format feishu-json --platform 飞书 --identity bot --self-id ou_demo_self \
  --coverage 2026-03:完整,2026-04:完整 --demo --out /tmp/demo-feishu
```

## 身份分列，别合并

bot 拉到的和你本人导出的，是两个视角、两份覆盖。分别跑两次流水线（`--identity bot` / `--identity 本人导出`），报表里分开成列。把两份加起来当「总沟通量」，等于把同一句话数两遍。

## 不只消息

任务、文档、日历、妙记同样能走 `feishu_find` → `feishu_read` 取出来，按 `skills/feishu-prep` / `skills/feishu-recap` 整理成带出处的事项清单，再进 `skills/multi-source-recap` 与微信材料合并核对。
