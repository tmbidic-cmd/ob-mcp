"""HTTP client for the OneBound (onebound.cn) API gateway.

The gateway speaks one uniform protocol for every platform/endpoint pair:

    {base_url}/{api_type}/{endpoint}/?key=..&secret=..&<api-specific params..>

and answers with one uniform JSON envelope:

    {"error": "...", "reason": "...", "error_code": "4016", "success": 0,
     "cache": 0, "api_info": "today:0 max:50 ...", "execution_time": "0.658",
     "request_id": "gw-...", ... , "item": {..}, "items": {..}}

`success` is `1` on success and `0` on failure — that is the field to gate on.
This module does the gating, so tool code never has to look at the envelope.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Mapping

import httpx

DEFAULT_BASE_URL = "http://api-gw.onebound.cn"
DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_CHARS = 60_000

# Parameters the gateway itself understands on every API, not just one.
UNIVERSAL_PARAMS = ("cache", "lang", "result_type", "version", "access_token")

# Envelope keys that are gateway bookkeeping, not the requested payload.
META_KEYS = frozenset(
    """
    error reason error_code success cache api_info execution_time server_time
    client_ip call_args api_type server_memory request_id last_id data_from
    translate lang version
    """.split()
)

# Bookkeeping we drop even in raw mode's trimmed `meta` view: pure noise for a model.
NOISE_KEYS = ("server_memory", "client_ip", "last_id")

_URL_RE = re.compile(r"""https?://[^\s"'\\]+""")
_SAFE_SEGMENT_RE = re.compile(r"[A-Za-z0-9_.\-]+")


class OneboundError(Exception):
    """A call that could not be completed, or the gateway reported a failure."""

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        doc_url: str | None = None,
        request_id: str | None = None,
        api_info: str | None = None,
        retryable: bool = False,
    ) -> None:
        self.code = code
        self.doc_url = doc_url
        self.request_id = request_id
        self.api_info = api_info
        self.retryable = retryable
        super().__init__(message)


@dataclass(frozen=True)
class Config:
    """Credentials and transport settings.

    Precedence is environment variable first, command-line argument as fallback
    (command line is what a client's mcp.json passes in, the env var is what a
    user exports into their shell).
    """

    key: str = ""
    secret: str = ""
    base_url: str = DEFAULT_BASE_URL
    timeout: float = DEFAULT_TIMEOUT
    lang: str = ""
    cache: str = ""

    @classmethod
    def load(
        cls,
        *,
        key: str | None = None,
        secret: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
        lang: str | None = None,
        cache: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> "Config":
        env = os.environ if env is None else env

        def pick(env_name: str, cli_value: str | None, default: str = "") -> str:
            return (env.get(env_name) or cli_value or default).strip()

        base = pick("ONEBOUND_BASE_URL", base_url, DEFAULT_BASE_URL).rstrip("/") or DEFAULT_BASE_URL
        raw_timeout = env.get("ONEBOUND_TIMEOUT") or timeout
        try:
            resolved_timeout = float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT
        except (TypeError, ValueError):
            resolved_timeout = DEFAULT_TIMEOUT

        return cls(
            key=pick("ONEBOUND_KEY", key),
            secret=pick("ONEBOUND_SECRET", secret),
            base_url=base,
            timeout=resolved_timeout,
            lang=pick("ONEBOUND_LANG", lang),
            cache=pick("ONEBOUND_CACHE", cache),
        )


def validate_segment(value: str, field: str) -> str:
    """Keep api_type/endpoint from escaping the gateway's path namespace."""
    value = (value or "").strip().strip("/")
    if not value or not _SAFE_SEGMENT_RE.fullmatch(value):
        raise OneboundError(
            f"非法的 {field}：{value!r}。只允许字母、数字、下划线、短横线和点，"
            f"且不能为空（例如 {field}='item_get'）。"
        )
    return value


def _build_query(params: Mapping[str, Any], config: Config) -> dict[str, str]:
    query: dict[str, str] = {"key": config.key}
    if config.secret:
        query["secret"] = config.secret
    # Slow-changing defaults the operator set on the server, overridable per call.
    for name in UNIVERSAL_PARAMS:
        default = getattr(config, name, "")
        if name not in params and default:
            query[name] = str(default)
    for name, value in params.items():
        if value is None or value == "" or value is False:
            continue
        query[name] = "1" if value is True else str(value)
    return query


def call_api(
    api_type: str,
    endpoint: str,
    params: Mapping[str, Any] | None = None,
    *,
    config: Config,
    retries: int = 2,
    raw: bool = False,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> dict[str, Any]:
    """Call one gateway endpoint and return a cleaned, model-friendly result."""
    if not config.key:
        raise OneboundError(
            "未配置 OneBound key。请设置环境变量 ONEBOUND_KEY（和可选的 ONEBOUND_SECRET），"
            "或在启动参数里传 --key / --secret。\n"
            "例如在 mcp.json 里：\"env\": {\"ONEBOUND_KEY\": \"你的key\", \"ONEBOUND_SECRET\": \"你的secret\"}"
        )

    api_type = validate_segment(api_type, "api_type")
    endpoint = validate_segment(endpoint, "endpoint")
    url = f"{config.base_url}/{api_type}/{endpoint}/"
    query = _build_query(params or {}, config)

    payload = _request_json(url, query, config, retries=retries)
    return _shape_result(payload, api_type=api_type, endpoint=endpoint, raw=raw, max_chars=max_chars)


def _request_json(url: str, query: dict[str, str], config: Config, *, retries: int) -> dict[str, Any]:
    attempt = 0
    # No proxy wrangling: the gateway is plain HTTP and users may sit behind one.
    while True:
        try:
            with httpx.Client(follow_redirects=True) as client:
                response = client.get(url, params=query, timeout=config.timeout)
        except httpx.ConnectError as exc:
            if attempt < retries:
                attempt += 1
                time.sleep(0.6 * attempt)
                continue
            raise OneboundError(
                f"连接不上 OneBound 网关 {url}（{exc}）。请检查网络/代理，"
                f"或用 ONEBOUND_BASE_URL 覆盖网关地址。",
                retryable=True,
            ) from exc
        except httpx.ConnectTimeout as exc:
            if attempt < retries:
                attempt += 1
                time.sleep(0.6 * attempt)
                continue
            raise OneboundError(f"连接 {url} 超时（{config.timeout}s）。", retryable=True) from exc
        except httpx.TimeoutException as exc:
            # A read timeout may mean the gateway is still billing us for this call;
            # retrying here would risk double spend, so we surface it instead.
            raise OneboundError(
                f"读取 {url} 响应超时（{config.timeout}s）。该次调用可能已计费，"
                f"建议先确认结果再用 cache=yes 重试。"
            ) from exc

        # 502/503/504 mean the gateway never handled the call, so a retry is safe.
        if response.status_code in (502, 503, 504) and attempt < retries:
            attempt += 1
            time.sleep(0.6 * attempt)
            continue
        break

    if response.status_code >= 400:
        body = response.text.strip()[:300]
        raise OneboundError(
            f"网关返回 HTTP {response.status_code}。响应片段：{body or '(空)'}"
        )

    body = response.text.strip()
    if not body:
        raise OneboundError(
            f"网关返回了空响应（HTTP {response.status_code}）。通常说明网关或上游接口暂时不可用，"
            f"稍后重试；如持续为空请联系 OneBound 客服。"
        )
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as exc:
        raise OneboundError(
            f"网关返回的不是 JSON（HTTP {response.status_code}，Content-Type="
            f"{response.headers.get('content-type', '?')}）。响应片段：{body[:300]}"
        ) from exc
    if not isinstance(parsed, dict):
        raise OneboundError(f"网关返回了意外的 JSON 结构：{str(parsed)[:300]}")
    return parsed


def _shape_result(
    payload: dict[str, Any],
    *,
    api_type: str,
    endpoint: str,
    raw: bool,
    max_chars: int,
) -> dict[str, Any]:
    success = payload.get("success")
    # `success` is the contract; `error` is belt-and-braces for odd responses.
    if success is None and "error" in payload:
        success = 0
    if success in (0, "0", False) or payload.get("error"):
        raise _error_from_envelope(payload, api_type=api_type, endpoint=endpoint)

    if raw:
        return _trim_noise(dict(payload))

    data = {k: v for k, v in payload.items() if k not in META_KEYS}
    meta = {
        k: v
        for k, v in payload.items()
        if k in META_KEYS and k not in NOISE_KEYS and v not in (None, "", [])
    }
    result: dict[str, Any] = {
        "ok": True,
        "api_type": api_type,
        "endpoint": endpoint,
        "data": data,
        "meta": meta,
    }
    _enforce_budget(result, max_chars)
    return result


def _error_from_envelope(
    payload: Mapping[str, Any], *, api_type: str, endpoint: str
) -> OneboundError:
    code = payload.get("error_code")
    code_str = str(code) if code is not None else None
    message = str(payload.get("reason") or payload.get("error") or "接口调用失败").strip()
    doc_url = _extract_doc_url(message)

    hint = _HINT_BY_CODE.get(code_str)
    if hint is None:
        lowered = message
        if "不是正版" in lowered or "已停用" in lowered:
            hint = "账号/接口未开通或被停用，请联系 OneBound 客服开通对应接口。"
        elif "key" in lowered.lower() and ("无效" in lowered or "错误" in lowered):
            hint = "key 或 secret 不对，请核对 ONEBOUND_KEY / ONEBOUND_SECRET。"

    parts = [message]
    if code_str:
        parts.append(f"[error_code={code_str}]")
    if hint:
        parts.append(f"提示：{hint}")
    if not doc_url:
        doc_url = f"https://open.onebound.cn/help/api/{api_type}.{endpoint}.html"
    parts.append(f"接口文档：{doc_url}")
    if payload.get("request_id"):
        parts.append(f"request_id={payload['request_id']}")
    if payload.get("api_info"):
        parts.append(f"额度: {payload['api_info']}")

    return OneboundError(
        "\n".join(parts),
        code=code_str,
        doc_url=doc_url,
        request_id=payload.get("request_id"),
        api_info=payload.get("api_info"),
    )


_HINT_BY_CODE: dict[str, str] = {
    "4016": "账号/接口未开通或被停用，请联系 OneBound 客服开通对应接口。",
}

# "接口文档：https://open.onebound.cn/help/api/taobao.item_get.html"
_TRAILING_PUNCT = "。.,;，；)）"


def _extract_doc_url(text: str) -> str | None:
    match = _URL_RE.search(text)
    if not match:
        return None
    return match.group(0).rstrip(_TRAILING_PUNCT)


def _trim_noise(payload: dict[str, Any]) -> dict[str, Any]:
    for name in NOISE_KEYS:
        payload.pop(name, None)
    return payload


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _enforce_budget(result: dict[str, Any], max_chars: int) -> None:
    """Shrink an oversized result in stages, recording what was given up.

    A single item_get can return tens of thousands of characters of image URLs
    and SKU trees, which is pure token burn for the model. The payload
    containers themselves (`item`, `items`) are dropped only as a last resort —
    they *are* the answer, so trimming their fattest fields first is much more
    useful than deleting everything at once.
    """
    if max_chars <= 0:
        return
    data = result.get("data")
    if not isinstance(data, dict) or not data:
        return

    def size() -> int:
        return len(_dump(result))

    if size() <= max_chars:
        return

    dropped: list[str] = []

    # Stage 1: the heaviest fields *inside* the payload containers.
    containers = [v for v in data.values() if isinstance(v, dict)] or [data]
    inner: list[tuple[int, dict[str, Any], str]] = []
    for container in containers:
        for key, value in container.items():
            if isinstance(value, (dict, list, str)):
                inner.append((len(_dump(value)), container, key))
    inner.sort(key=lambda entry: entry[0], reverse=True)
    for _, container, key in inner:
        if size() <= max_chars:
            break
        container.pop(key, None)
        dropped.append(key)

    # Stage 2: if the containers themselves are still too big, give them up too.
    if size() > max_chars:
        outer: list[tuple[int, str]] = [
            (len(_dump(value)), key) for key, value in data.items()
        ]
        outer.sort(key=lambda entry: entry[0], reverse=True)
        for _, key in outer:
            if size() <= max_chars:
                break
            data.pop(key, None)
            dropped.append(key)

    # Stage 3: last resort — a raw preview still beats an over-budget response.
    if size() > max_chars:
        original = result["data"]
        preview = _dump(original)[: max(max_chars // 2, 200)]
        result["data"] = {"_preview": preview}
        dropped.append("(整个 data 已截断为字符串预览)")

    if dropped:
        result["_note"] = (
            f"结果过大，已省略字段：{', '.join(dropped)}。"
            f"需要这些字段时，缩小请求范围，或用 max_chars 提高上限。"
        )
