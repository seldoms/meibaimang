# feishu-local：本机飞书 MCP 网关

把飞书官方 CLI（`lark-cli`）包成一个 stdio MCP 服务，让任意支持 MCP 的客户端（Claude Desktop、Codex、Cursor 等）能查目录、读数据；**写操作必须经本人在终端逐条批准**。不含任何密钥，认证完全交给 `lark-cli` 自己管理。

## 前置条件

- Python 3.12（`>=3.12,<3.13`），推荐用 [uv](https://docs.astral.sh/uv/) 管理
- Node.js + npm，用于安装飞书官方 CLI
- 一个飞书开放平台应用（bot 身份）；如需 user 身份，另行完成 CLI 的本人登录授权

```bash
# 1. 安装飞书 CLI 到 ~/.local（bridge.py 默认到 ~/.local/lib/node_modules/@larksuite/cli/bin/lark-cli 找它）
npm install -g --prefix ~/.local @larksuite/cli

# 2. 完成 CLI 认证（按 CLI 提示配置应用凭证并登录，凭证不经过本服务）
~/.local/lib/node_modules/@larksuite/cli/bin/lark-cli auth status

# 3. 安装本服务依赖（锁定版本：mcp==1.28.1、jsonschema==4.26.0）
cd tools/feishu-local
uv sync --locked
```

如果你的 `lark-cli` 装在别处，改 `bridge.py` 顶部的 `CLI` 常量即可（`smoke_test.py` 会校验这一行的默认值，改动后请同步调整测试）。

## 注册到 MCP 客户端

以 stdio 方式注册，命令示例（按你的客户端配置格式换算）：

```json
{
  "mcpServers": {
    "feishu-local": {
      "command": "/绝对路径/tools/feishu-local/.venv/bin/python",
      "args": ["-I", "-B", "/绝对路径/tools/feishu-local/server.py", "serve"]
    }
  }
}
```

- 默认只允许 **bot** 身份。确需本人身份时，由本人显式追加 `--allow-user`；服务不会隐式切换或回退身份。
- `--state <目录>` 可自定义批准记录目录，默认在 `$XDG_STATE_HOME/feishu-local`（未设置则 `~/.local/state/feishu-local`）。

## 七个工具

| 工具 | 作用 | 风险 |
| --- | --- | --- |
| `feishu_status` | 认证状态、可选 user scopes、目录规模 | 只读 |
| `feishu_find` | 按中文关键词/业务域检索操作目录（如“搜索消息”） | 本地 |
| `feishu_describe` | 查看某操作的精确参数、风险级别、支持身份、scope | 本地 |
| `feishu_read` | 执行只读操作；写操作在这里一律拒绝 | 只读 |
| `feishu_prepare_write` | 准备写请求，**绝不执行**，返回批准命令 | 本地 |
| `feishu_apply_write` | 执行已批准的一次性写请求 | 写 |
| `feishu_pending_writes` | 列出待处理写请求及批准/过期状态 | 本地 |

## 写操作批准流程

```
模型 feishu_prepare_write ──► 返回 approval_id + approval_command（含全部参数）
本人 在交互式终端运行 approval_command，核对后输入 y（高风险须输入 APPROVE）
模型 feishu_apply_write(approval_id) ──► 执行一次
```

安全设计：

- 批准 **15 分钟过期**、**一次性消费**；失败不自动重试，须重新准备。
- 批准绑定请求内容的 **SHA-256 摘要**，参数被改动即失效。
- `approve` 必须在交互式 TTY 中完成，模型无法代替本人批准。
- 目录来自 CLI 静态 schema，实际授权以调用返回的 `missing_scopes` 为准。

## 常用命令行

```bash
.venv/bin/python -I -B server.py pending            # 列出待处理写请求
.venv/bin/python -I -B server.py approve <id>       # 本人批准
.venv/bin/python -I -B server.py reject <id>        # 本人拒绝
```

## 离线验收

```bash
.venv/bin/python -B smoke_test.py
```

测试用假 CLI 替换真实调用，验证身份约束、批准过期/一次性/摘要校验、参数校验等，不联网、不需要真实凭证。

## 与消息流水线的衔接

用 `feishu_find` 找到 `im +chat-messages-list` 等操作，`feishu_read` 分页拉取消息存成 JSON，再交给 `tools/message-pipeline/messages.py` 归一化出报表。完整步骤见仓库 `docs/feishu.md` 与 `skills/feishu-prep`、`skills/message-pipeline`。
