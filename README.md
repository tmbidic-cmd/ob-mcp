# ob-mcp

把 [OneBound](https://open.onebound.cn/help/api/)（onebound.cn）API 网关包装成 MCP Server，
让 Claude Code / Claude Desktop / Cursor 等支持 MCP 的客户端直接查淘宝、天猫、1688、
京东等平台的商品数据。

装好之后，在对话里说一句"帮我查一下这个淘宝商品 717940572179 的详情"，模型就会自己调接口。

## 安装

### 0. 先装 uv（只需一次）

`uvx` 是 uv 自带的，先确认有没有：

```bash
uvx --version
```

没有的话任选一种：

```bash
# Windows (PowerShell)
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"

# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# 已经有 Python 的话
pip install uv
```

> 装 MCP Server 不需要你先 clone 这个仓库，也不需要 Python 环境 ——
> uvx 会自己把包拉下来、建一个临时的隔离环境跑起来。

### 1. Claude Code —— 一条命令

```bash
claude mcp add onebound \
  --env ONEBOUND_KEY=你的key \
  --env ONEBOUND_SECRET=你的secret \
  -- uvx --from git+https://github.com/tmbidic-cmd/ob-mcp ob-mcp
```

说明：`--` 前面是 `claude mcp add` 自己的参数，后面才是它以后要启动的 server 命令。
加完**重启 Claude Code** —— MCP Server 是客户端启动时拉起来的，不重启不会加载。

### 2. Claude Desktop / Cursor —— 写 JSON

```json
{
  "mcpServers": {
    "onebound": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/tmbidic-cmd/ob-mcp", "ob-mcp"],
      "env": {
        "ONEBOUND_KEY": "你的key",
        "ONEBOUND_SECRET": "你的secret"
      }
    }
  }
}
```

| 客户端 | 配置文件 |
| --- | --- |
| Claude Code | 项目根 `.mcp.json`，或 `claude mcp add` 写入用户级配置 |
| Claude Desktop (Windows) | `%APPDATA%\Claude\claude_desktop_config.json` |
| Claude Desktop (macOS) | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Cursor | 项目根 `.cursor/mcp.json` |

改完同样要重启客户端。

### 3. 锁定版本（可选）

URL 后面加 `@<tag>` 就锁定到那个版本，适合需要稳定复现的场景：

```bash
uvx --from git+https://github.com/tmbidic-cmd/ob-mcp@v0.1.1 ob-mcp
```

不写 `@` 时，uvx 每次会解析远端默认分支的最新 commit 并按那个 commit 构建
（构建日志里会打印解析到的 commit 号）。

### 升级

MCP Server 没有常驻进程，改了配置重启客户端就是升级。想立刻拿到最新版：

```bash
uvx --refresh --from git+https://github.com/tmbidic-cmd/ob-mcp ob-mcp --version
```

## 怎么确认装好了

在客户端里问一句"查一下淘宝商品 974408101673 的详情"。三种结果都说明**链路是通的**：

| 结果 | 含义 |
| --- | --- |
| 返回商品数据 | 全部正常 |
| 提示未配置 key | MCP 通了，只是没填 key |
| `error_code=4016` / `4013` | MCP 通了，key 的接口没开通或已过期 |

最快的自检是让它调 `onebound_params_reference` —— 这个工具不联网，能返回就说明 MCP 连上了。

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

## 常见报错

网关照约定**失败也返回 HTTP 200**，成败看响应里的 `success` 字段。本包已经按这个字段判定，
失败时会把 `reason` / `error_code` / 额度 / 文档链接一起抛出来，模型能直接读懂。

| `error_code` | 含义 | 怎么办 |
| --- | --- | --- |
| `4013` | key 已过期（消息里带 `expires:日期`） | 续费或换新 key |
| `4016` | 接口未开通 / 已停用 | 联系 OneBound 客服开通该接口 |
| 其它 | 见返回消息本身和 `request_id` | 拿 `request_id` 找客服 |

工具调不出来、列表里根本没有 `onebound` —— 那是 MCP Server 没起来，不是 key 的问题。
先单独跑一次 `uvx --from git+https://github.com/tmbidic-cmd/ob-mcp ob-mcp --version`，
能打印版本号说明 uvx 这条链是好的，再去检查客户端的配置文件。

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
  `item` / `items` 这类载荷本身是最后才丢的 —— 先丢它们里面最占体积的字段，
  比整个删掉有用得多。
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

## 发布新版本

改完代码推上去，用户那边重启客户端就会拿到（uvx 按 commit 解析）。要发一个可引用的版本：

```bash
# 1. 改两个地方的版本号（必须一致）
#    pyproject.toml 的 version 和 src/ob_mcp/__init__.py 的 __version__
git commit -am "bump version to 0.1.x"
git tag v0.1.x
git push && git push --tags
```

## 开发时才遇到的三个坑

写在这里是因为都会浪费你半小时，而且症状都很误导。
**普通用户装 MCP Server 不会碰到这些** —— 那是 git 安装路径的好处：uvx 自己
clone 到自己的缓存目录，跟用户的目录名、本地路径都无关。

### 1. 改了代码，客户端还是跑旧的 —— uvx 的构建缓存

`uvx --from <本地路径>` 对本地目录的构建产物是按 `(路径, 版本号)` 缓存的，不看文件内容。
所以改完源码、版本号还是 `0.1.0` 的时候，uvx 会直接用上次构建的旧包。

已经开始怀疑人生的话，这个症状最坑：报错指向的行号**和当前源码对不上**。

这几个都没用（都实测过）：

```bash
uvx --refresh ...      # ❌ 不清本地路径构建
uvx --reinstall ...    # ❌
uv cache clean ob-mcp  # ❌
```

**改用 `git+https://...` 形式的源就没这个问题** —— uv 按解析到的 commit 缓存，
新 commit 自然触发重建。非要用本地路径的话，唯一可靠的办法是改版本号
（改 `pyproject.toml` 和 `src/ob_mcp/__init__.py` 两处），或换个路径。

> 本包当前版本号是 `0.1.1` 而不是 `0.1.0`，就是因为这个目录下已经有一份
> 被污染的 `0.1.0` 缓存构建。

### 2. 中文路径装不了 editable 模式

`uv pip install -e .` 生成的 `.pth` 文件里写的是源码绝对路径，
Windows 下按本地代码页（GBK）读取，中文路径会解码失败，
于是 `import ob_mcp` 直接 `ModuleNotFoundError` ——
**但 `uv pip list` 显示它明明装好了**。

用 `uv pip install .`（非 editable）把文件复制进 site-packages 就没事了。

### 3. mcp 2.x 改了 API 名

`mcp` 2.0 把 `FastMCP` 改名成了 `MCPServer`，`from mcp.server.fastmcp import FastMCP`
会直接报 `No module named 'mcp.server.fastmcp'`。

本包按 2.x 写，并在 `pyproject.toml` 里锁了 `mcp>=2.0,<3`。

另外 mcp 2.x 里，工具里抛出的**普通异常会被包成一句无信息的
`Error executing tool xxx`**，模型看不到细节。所以本包统一抛
`mcp.server.mcpserver.exceptions.ToolError` —— 它会把原始消息原样传给模型。
写自己的 MCP 工具时这个坑很值得注意。
