# ob-mcp

把 [OneBound](https://open.onebound.cn/help/api/)（onebound.cn）API 网关包装成 MCP Server，
让 Claude Code / Claude Desktop / Cursor 等支持 MCP 的客户端可以直接调用淘宝、天猫、
1688、京东等平台的商品数据接口。

装好之后，用户只要在对话里说"帮我查一下这个淘宝商品的详情和评价"，模型就会自己调接口。

## 用户怎么装（三种方式，任选一种）

### 1. 本地包 + uvx（推荐，最适合自己长期用）

```json
{
  "mcpServers": {
    "onebound": {
      "command": "uvx",
      "args": ["--from", "D:/path/to/ob-mcp", "ob-mcp"],
      "env": {
        "ONEBOUND_KEY": "你的key",
        "ONEBOUND_SECRET": "你的secret"
      }
    }
  }
}
```

发布到 PyPI 之后 `args` 可以简化成 `["ob-mcp"]`，用户完全不用 clone 代码。

### 2. pip 安装 + 直接启动

```bash
pip install .        # 或发布后 pip install ob-mcp
export ONEBOUND_KEY=你的key
export ONEBOUND_SECRET=你的secret
ob-mcp
```

### 3. Claude Code 一条命令接入

```bash
claude mcp add onebound --env ONEBOUND_KEY=你的key --env ONEBOUND_SECRET=你的secret -- uvx --from D:/path/to/ob-mcp ob-mcp
```

### 配置文件放哪

| 客户端 | 配置文件 |
| --- | --- |
| Claude Code | 项目根 `.mcp.json`，或 `claude mcp add` 写入用户级配置 |
| Claude Desktop (Windows) | `%APPDATA%\Claude\claude_desktop_config.json` |
| Claude Desktop (macOS) | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Cursor | 项目根 `.cursor/mcp.json` |

改完配置**要重启客户端**，MCP Server 是在客户端启动时拉起来的。

## 配置项

| 环境变量 | 命令行参数 | 说明 |
| --- | --- | --- |
| `ONEBOUND_KEY` | `--key` | **必填**，OneBound 的 API key |
| `ONEBOUND_SECRET` | `--secret` | API secret（有的账号可以不填） |
| `ONEBOUND_BASE_URL` | `--base-url` | 网关地址，默认 `http://api-gw.onebound.cn` |
| `ONEBOUND_TIMEOUT` | `--timeout` | 单次请求超时秒数，默认 `30` |
| `ONEBOUND_LANG` | `--lang` | 默认返回语言 `cn` / `en` / `ru` |
| `ONEBOUND_CACHE` | `--cache` | 默认 `cache` 取值 `yes` / `no` |

**优先级：环境变量 > 命令行参数。** 两个都设了的话环境变量生效。

每个用户填自己的 key，服务端不托管任何密钥 —— 你不会替别人背额度。

## 暴露的工具

| 工具 | 对应接口 | 说明 |
| --- | --- | --- |
| `taobao_item_get` | `taobao/item_get` | 商品详情（标题、价格、销量、图片、SKU、属性） |
| `taobao_item_search` | `taobao/item_search` | 关键词搜索商品 |
| `taobao_item_review` | `taobao/item_review` | 商品评价 |
| `taobao_seller_info` | `taobao/seller_info` | 卖家 / 店铺信息 |
| `onebound_call` | 任意 `{api_type}/{endpoint}` | **通用透传**，没封装的接口都走这里 |
| `onebound_params_reference` | — | 列出通用参数和错误码含义，不联网 |

### 关于参数名的一个诚实说明

前四个专用工具里，**只有 `taobao_item_get` 的参数是拿真实调用验证过的**
（`num_iid` / `is_promotion` / `cache` / `_show_request`）。

其余工具的参数名（`q` / `page` / `cat` / `sort` / `nick`）是按 onebound 的通用约定写的，
没有官方文档逐字确认 —— OneBound 的文档站需要登录，而且网关在 key 校验通过之前
不会做参数校验，所以从外部没法验证。

这不会造成硬故障，但要注意：**传错参数名时网关会静默忽略，不会报错**，
表现为"筛选条件没生效"。所以：

- 每个专用工具都留了 `extra` 字典，参数可以原样透传；
- 拿不准的接口直接用 `onebound_call`；
- 参数名以登录后的官方文档为准：
  `https://open.onebound.cn/help/api/{平台}.{接口}.html`

## 设计要点

- **按 `success` 字段判定成败**：网关失败时也返回 HTTP 200，用 `success=1/0`
  区分，失败会把 `reason` / `error_code` / `request_id` / 文档链接一起抛出来，
  模型能直接读懂并自己纠正参数。
- **结果自动瘦身**：单次 `item_get` 的原始 JSON 可能几万字符。默认超过 60000
  字符就会按体积从大到小省略字段，并在 `_note` 里说明省略了什么、
  怎么调大上限（`max_chars`）。想拿原始数据用 `raw=True`。
- **额度可见**：每个返回的 `meta.api_info` 就是当天额度用量。
- **重试只重试安全的**：连接失败、502/503/504 会重试；
  **读超时不会重试**，因为那次调用可能已经计费了，重试就是重复扣额度。
- **路径白名单**：`api_type` / `endpoint` 只允许字母数字下划线短横线点，
  防止被拼出任意 URL。

## 本地开发

```bash
uv venv --python 3.11
uv pip install .            # 注意：用 . 而不是 -e .，原因见下面第 2 条
.venv/Scripts/python.exe -m ob_mcp --key 你的key --secret 你的secret
```

跑测试：

```bash
# 31 个单元测试，用假 HTTP 传输，不需要 key，不消耗额度
.venv/Scripts/python.exe -m unittest discover -s tests -v

# 端到端：真的连网关，需要 key
ONEBOUND_KEY=你的key ONEBOUND_SECRET=你的secret .venv/Scripts/python.exe tests/smoke.py
```

用 MCP Inspector 调试：

```bash
npx @modelcontextprotocol/inspector .venv/Scripts/python.exe -m ob_mcp
```

## 三个实测踩过的坑

写在这里是因为都会浪费你半小时，而且症状都很误导。

### 1. 改了代码，客户端还是跑旧的 —— uv 的构建缓存

`uvx` 对**本地路径**的构建产物是按 `(路径, 版本号)` 缓存的，不看文件内容。
所以改完源码、版本号还是 `0.1.0` 的时候，`uvx` 会直接用上次构建的旧包。

已经开始怀疑人生的话，这个症状最坑：报错指向的行号**和当前源码对不上**。

这几个都没用（都实测过）：

```bash
uvx --refresh ...      # ❌ 不清本地路径构建
uvx --reinstall ...    # ❌
uv cache clean ob-mcp  # ❌
```

**唯一可靠的办法是改版本号**（改 `pyproject.toml` 和 `src/ob_mcp/__init__.py` 两处）：

```bash
# 或者绕开缓存，换个路径
cp -r . /tmp/ob-mcp-dev && uvx --from /tmp/ob-mcp-dev ob-mcp
```

> 顺带一提：本包当前版本号是 `0.1.1` 而不是 `0.1.0`，就是因为
> 这个目录下已经有一份被污染的 `0.1.0` 缓存构建。

### 2. 中文路径装不了 editable 模式

`uv pip install -e .` 生成的 `.pth` 文件里写的是源码绝对路径，
Windows 下按本地代码页（GBK）读取，中文路径会解码失败，
于是 `import ob_mcp` 直接 `ModuleNotFoundError` ——
**但 `uv pip list` 显示它明明装好了**。

你的目录叫 `ob_mcp测试`，正好会撞上。用 `uv pip install .`（非 editable）
把文件复制进 site-packages 就没事了。

### 3. mcp 2.x 改了 API 名

`mcp` 2.0 把 `FastMCP` 改名成了 `MCPServer`，`from mcp.server.fastmcp import FastMCP`
会直接报 `No module named 'mcp.server.fastmcp'`。

本包按 2.x 写，并在 `pyproject.toml` 里锁了 `mcp>=2.0,<3`。

另外 mcp 2.x 里，工具里抛出的**普通异常会被包成一句无信息的
`Error executing tool xxx`**，模型看不到细节。所以本包统一抛
`mcp.server.mcpserver.exceptions.ToolError`——它会把原始消息原样传给模型。
写自己的 MCP 工具时这个坑很值得注意。

## 怎么确认装好了

在客户端里问一句"查一下淘宝商品 974408101673 的详情"。如果没配 key，
工具会返回一段明确的中文提示告诉你怎么配；如果 key 能通但接口没开通，
会返回 `error_code=4016` 和接口文档链接。两种情况都说明**链路是通的**。

真的想快速自检，直接在对话里让它调 `onebound_params_reference`——
这个工具不联网，能返回就说明 MCP 连上了。
