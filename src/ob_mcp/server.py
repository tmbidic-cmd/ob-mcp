"""MCP server exposing the OneBound (onebound.cn) API gateway as agent tools."""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__
from .client import (
    DEFAULT_BASE_URL,
    DEFAULT_MAX_CHARS,
    DEFAULT_TIMEOUT,
    UNIVERSAL_PARAMS,
    Config,
    OneboundError,
    call_api,
)

INSTRUCTIONS = """\
通过 OneBound (onebound.cn) 网关查询淘宝/天猫等平台的电商数据。

- 优先用有类型提示的专用工具（taobao_item_get / taobao_item_search / ...）。
- 专用工具没有覆盖的参数，用 taobao_item_search 等工具的 extra 字典传入。
- 其它平台或其它接口，用 onebound_call(api_type, endpoint, params) 直接透传。
- 每次调用返回里都带 meta.api_info，可以看到当天的调用量额度。
- 结果偏慢时加 cache=yes 走缓存；要拿最新数据用 cache=no（默认）。
"""

mcp = MCPServer("ob-mcp", instructions=INSTRUCTIONS, version=__version__)

# Populated by main(); module-level so the tool functions can read it.
_CONFIG = Config.load()


def _call(
    endpoint: str,
    params: dict[str, Any],
    *,
    api_type: str = "taobao",
    raw: bool = False,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> dict[str, Any]:
    try:
        return call_api(
            api_type,
            endpoint,
            params,
            config=_CONFIG,
            raw=raw,
            max_chars=max_chars,
        )
    except OneboundError as exc:
        # ToolError keeps our message intact for the model to read; a bare
        # exception would be swallowed into "Error executing tool ...".
        raise ToolError(str(exc)) from exc


def _merge(extra: dict[str, Any] | None, **named: Any) -> dict[str, Any]:
    """Explicit arguments win over the caller's extra dict; drop empty values."""
    params = dict(extra or {})
    for key, value in named.items():
        if value is None or value == "":
            continue
        params[key] = value
    return params


def _require(value: str | None, name: str, example: str) -> str:
    """Fail fast on a blank required argument instead of letting the gateway guess."""
    value = (value or "").strip()
    if not value:
        raise ToolError(
            f"缺少必填参数 {name}，例如 {example}。"
            f"如果这个参数应该由 extra 传入，请把它写进 extra 字典。"
        )
    return value


@mcp.tool()
def taobao_item_get(
    num_iid: str,
    is_promotion: int = 0,
    cache: str = "no",
    lang: str = "",
    show_request: bool = False,
    max_chars: int = DEFAULT_MAX_CHARS,
    raw: bool = False,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """淘宝/天猫商品详情（taobao.item_get）。

    按商品 ID 返回标题、价格、销量、图片、SKU、属性等完整信息。

    Args:
        num_iid: 商品 ID，例如 "974408101673"。必须用字符串传，避免大整数丢精度。
        is_promotion: 1 = 返回促销价信息，0 = 只返回普通价格（默认 0）。
        cache: "yes" 走网关缓存（快、省额度），"no" 取实时数据（默认）。
        lang: 返回语言，"cn" / "en" / "ru"；留空用网关默认中文。
        show_request: True = 结果里附带网关实际发出的请求（排查用）。
        max_chars: 返回结果字符上限，超出会省略最占体积的字段（默认 60000）。
        raw: True = 返回网关原始信封，不做清洗。
        extra: 其它透传参数，例如 {"version": "2"}。
    """
    params = _merge(
        extra,
        num_iid=_require(num_iid, "num_iid", '"974408101673"'),
        is_promotion=is_promotion,
        cache=cache,
        lang=lang,
    )
    if show_request:
        params["_show_request"] = 1
    return _call("item_get", params, raw=raw, max_chars=max_chars)


@mcp.tool()
def taobao_item_search(
    q: str = "",
    page: int = 1,
    cat: str = "",
    sort: str = "",
    cache: str = "no",
    lang: str = "",
    max_chars: int = DEFAULT_MAX_CHARS,
    raw: bool = False,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """淘宝/天猫关键词搜索商品（taobao.item_search）。

    Args:
        q: 搜索关键词，例如 "连衣裙"。留空则按 cat 分类浏览。
        page: 页码，从 1 开始（默认 1）。
        cat: 商品分类 ID，例如 "50010850"。
        sort: 排序方式，按 onebound 文档取值（如 "sales" 销量、"price" 价格）。
        cache: "yes" 走缓存，"no" 取实时数据（默认）。
        lang: "cn" / "en" / "ru"，留空用网关默认中文。
        max_chars: 返回结果字符上限（默认 60000）。
        raw: True = 返回网关原始信封。
        extra: 其它透传参数（筛选条件等）。参数名以 OneBound 文档为准，
            传错名字网关会忽略而不报错，所以先查文档再传。
    """
    params = _merge(extra, q=q, page=page, cat=cat, sort=sort, cache=cache, lang=lang)
    return _call("item_search", params, raw=raw, max_chars=max_chars)


@mcp.tool()
def taobao_item_review(
    num_iid: str,
    page: int = 1,
    cache: str = "no",
    lang: str = "",
    max_chars: int = DEFAULT_MAX_CHARS,
    raw: bool = False,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """淘宝/天猫商品评价列表（taobao.item_review）。

    Args:
        num_iid: 商品 ID（字符串）。
        page: 页码，从 1 开始（默认 1）。
        cache: "yes" 走缓存，"no" 取实时数据（默认）。
        lang: "cn" / "en" / "ru"，留空用网关默认中文。
        max_chars: 返回结果字符上限（默认 60000）。
        raw: True = 返回网关原始信封。
        extra: 其它透传参数。
    """
    params = _merge(
        extra,
        num_iid=_require(num_iid, "num_iid", '"974408101673"'),
        page=page,
        cache=cache,
        lang=lang,
    )
    return _call("item_review", params, raw=raw, max_chars=max_chars)


@mcp.tool()
def taobao_seller_info(
    nick: str = "",
    cache: str = "no",
    lang: str = "",
    max_chars: int = DEFAULT_MAX_CHARS,
    raw: bool = False,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """淘宝/天猫卖家（店铺）信息（taobao.seller_info）。

    Args:
        nick: 卖家昵称/店铺标识。
        cache: "yes" 走缓存，"no" 取实时数据（默认）。
        lang: "cn" / "en" / "ru"，留空用网关默认中文。
        max_chars: 返回结果字符上限（默认 60000）。
        raw: True = 返回网关原始信封。
        extra: 其它透传参数，例如 {"seller_id": "..."} / {"shop_id": "..."}，
            具体用哪个字段以 OneBound 文档为准。
    """
    params = _merge(extra, nick=nick, cache=cache, lang=lang)
    return _call("seller_info", params, raw=raw, max_chars=max_chars)


@mcp.tool()
def onebound_call(
    api_type: str,
    endpoint: str,
    params: dict[str, Any] | None = None,
    cache: str = "no",
    lang: str = "",
    max_chars: int = DEFAULT_MAX_CHARS,
    raw: bool = False,
) -> dict[str, Any]:
    """通用透传：调用 OneBound 网关上任意平台、任意接口。

    请求将被拼成 {base_url}/{api_type}/{endpoint}/?key=..&secret=..&<params..>。
    未知或未开通常用工具时用这个，参数原样转发给网关。

    Args:
        api_type: 平台标识，例如 "taobao"、"tmall"、"1688"、"jd"、"pdd"。
        endpoint: 接口名，例如 "item_get"、"item_search"、"item_review"、"upload_img"。
        params: 接口参数键值对，例如 {"num_iid": "974408101673", "is_promotion": 1}。
            键名以 OneBound 文档为准；未知键会被网关忽略而不报错。
        cache: "yes" 走缓存，"no" 取实时数据（默认）。
        lang: "cn" / "en" / "ru"，留空用网关默认中文。
        max_chars: 返回结果字符上限（默认 60000）。
        raw: True = 返回网关原始信封，不做清洗（排查问题时用）。
    """
    merged = dict(params or {})
    for name, value in (("cache", cache), ("lang", lang)):
        if value and name not in merged:
            merged[name] = value
    return _call(endpoint, merged, api_type=api_type, raw=raw, max_chars=max_chars)


@mcp.tool()
def onebound_params_reference() -> dict[str, Any]:
    """列出网关的通用参数和网关调用规则（不发起网络请求，可随时调用）。

    用于确认 key/secret/cache/lang 这类通用参数怎么传，以及错误码含义。
    注意：这不是接口参数文档，各接口自己的参数（如 num_iid）请查
    https://open.onebound.cn/help/api/{平台}.{接口}.html
    """
    return {
        "endpoint_format": f"{_CONFIG.base_url}/{{api_type}}/{{endpoint}}/?key=..&secret=..&<params>",
        "universal_params": {
            "key": "你的 API key（已由本服务配置，无需在工具参数里传）",
            "secret": "你的 API secret（已由本服务配置）",
            "cache": "[yes,no] 默认 yes；本服务默认按 no 传（取实时数据）",
            "lang": "[cn,en,ru] 返回语言，默认 cn",
            "result_type": "[json,xml,serialize,var_export] 返回格式，默认 json",
            "version": "API 版本",
            "access_token": "部分淘宝授权接口需要",
        },
        "response_envelope": {
            "success": "1 = 成功，0 = 失败（本服务已按此字段判定，失败会直接报错）",
            "error / reason": "失败原因",
            "error_code": "失败码，例如 4016 = 接口未开通/已停用",
            "api_info": "额度信息，如 today:0 max:50",
            "request_id": "排查问题时提供给客服",
            "cache": "本次结果是否来自缓存",
        },
        "notes": [
            "结果过大时本服务会省略最占体积的字段并在 _note 里说明，可用 max_chars 调大上限。",
            "传错参数名通常不会报错，只会被网关忽略 —— 参数名请以官方文档为准。",
            f"已配置的通用参数：{', '.join(name for name in UNIVERSAL_PARAMS if getattr(_CONFIG, name, '')) or '(无)'}",
        ],
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ob-mcp",
        description="OneBound (onebound.cn) API gateway MCP server.",
    )
    parser.add_argument("--key", help="OneBound API key（等价于环境变量 ONEBOUND_KEY，环境变量优先）")
    parser.add_argument("--secret", help="OneBound API secret（等价于 ONEBOUND_SECRET）")
    parser.add_argument(
        "--base-url",
        help=f"网关地址，默认 {DEFAULT_BASE_URL}（等价于 ONEBOUND_BASE_URL）",
    )
    parser.add_argument("--timeout", type=float, help=f"单次请求超时秒数，默认 {DEFAULT_TIMEOUT}")
    parser.add_argument("--lang", help="默认返回语言 cn/en/ru（等价于 ONEBOUND_LANG）")
    parser.add_argument("--cache", help="默认 cache 取值 yes/no（等价于 ONEBOUND_CACHE）")
    parser.add_argument("--version", action="version", version=f"ob-mcp {__version__}")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    global _CONFIG
    # Keep the JSON-RPC stderr channel readable: one log line per HTTP call is noise.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    args = _parse_args(argv)
    _CONFIG = Config.load(
        key=args.key,
        secret=args.secret,
        base_url=args.base_url,
        timeout=args.timeout,
        lang=args.lang,
        cache=args.cache,
    )
    if not _CONFIG.key:
        # stderr only — stdout carries the JSON-RPC stream.
        print(
            "[ob-mcp] 警告：未配置 ONEBOUND_KEY，工具调用会失败。\n"
            "[ob-mcp] 请设置环境变量 ONEBOUND_KEY（可选 ONEBOUND_SECRET），或传 --key/--secret。",
            file=sys.stderr,
        )
    try:
        mcp.run()
    except KeyboardInterrupt:  # pragma: no cover - interactive shutdown
        pass


if __name__ == "__main__":
    main()
