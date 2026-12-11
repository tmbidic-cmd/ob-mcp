"""Unit tests for the OneBound client, using a fake HTTP transport.

The success path can't be exercised against the live gateway without a working
key, so it is pinned here with recorded-shape envelopes.

    .venv/Scripts/python.exe -m unittest discover -s tests -v
"""

import json
import sys
import pathlib
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import httpx  # noqa: E402

from ob_mcp import client  # noqa: E402
from ob_mcp.client import Config, OneboundError, call_api  # noqa: E402


def make_item(size: int) -> dict:
    return {
        "num_iid": "974408101673",
        "title": "测试商品",
        "price": "129.00",
        "item_imgs": [{"url": f"https://img.example.com/{i}.jpg"} for i in range(size)],
        "sku": {"sku_id": "1", "price": "129.00", "org_price": "199.00"},
        "props": [{"name": "品牌", "value": "测试"}] * size,
    }


def envelope(item: dict | None = None, **overrides) -> str:
    payload = {
        "item": item if item is not None else make_item(3),
        "success": 1,
        "cache": 0,
        "api_info": "today:1 max:50 all[12=1+0+11];expires:2026-12-31",
        "execution_time": "0.658",
        "server_memory": "5.11MB",
        "client_ip": "220.177.181.53",
        "last_id": "delay",
        "request_id": "gw-abc123",
        "server_time": "Beijing/2026-12-11 10:31:41",
        "data_from": "official",
        "call_args": [],
        "api_type": "taobao",
    }
    payload.update(overrides)
    return json.dumps(payload, ensure_ascii=False)


ERROR_ENVELOPE = json.dumps(
    {
        "error": "[test]API接口已停用",
        "reason": "[test]API接口已停用。 接口文档：https://open.onebound.cn/help/api/taobao.item_get.html",
        "error_code": "4016",
        "success": 0,
        "data_from": "system",
        "api_info": "today:0 max:50",
        "request_id": "gw-err",
    },
    ensure_ascii=False,
)


class FakeResponse:
    def __init__(self, status_code=200, text="", content_type="application/json"):
        self.status_code = status_code
        self.text = text
        self.headers = {"content-type": content_type}


class FakeClient:
    """Stands in for httpx.Client, replaying scripted responses."""

    scripted: list = []
    calls: list = []

    def __init__(self, **kwargs):
        FakeClient.init_kwargs = kwargs

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url, params=None, timeout=None):
        FakeClient.calls.append({"url": url, "params": params, "timeout": timeout})
        item = FakeClient.scripted.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def patched(scripted: list):
    FakeClient.scripted = scripted
    FakeClient.calls = []
    return mock.patch.object(client.httpx, "Client", FakeClient)


class ConfigTests(unittest.TestCase):
    def test_env_wins_over_cli(self):
        cfg = Config.load(
            key="cli-key",
            secret="cli-secret",
            env={"ONEBOUND_KEY": "env-key", "ONEBOUND_SECRET": "env-secret"},
        )
        self.assertEqual(cfg.key, "env-key")
        self.assertEqual(cfg.secret, "env-secret")

    def test_cli_is_fallback_when_env_blank(self):
        cfg = Config.load(key="cli-key", secret="cli-secret", env={})
        self.assertEqual(cfg.key, "cli-key")
        self.assertEqual(cfg.secret, "cli-secret")

    def test_bad_timeout_env_falls_back_to_default(self):
        cfg = Config.load(env={"ONEBOUND_TIMEOUT": "not-a-number"})
        self.assertEqual(cfg.timeout, client.DEFAULT_TIMEOUT)

    def test_base_url_trailing_slash_stripped(self):
        cfg = Config.load(env={"ONEBOUND_BASE_URL": "https://example.com/"})
        self.assertEqual(cfg.base_url, "https://example.com")


class QueryTests(unittest.TestCase):
    def test_empty_values_omitted_but_zero_kept(self):
        config = Config(key="k", secret="s")
        params = {"num_iid": "123", "lang": "", "is_promotion": 0, "show": None}
        query = client._build_query(params, config)
        self.assertNotIn("lang", query)
        self.assertNotIn("show", query)
        self.assertEqual(query["is_promotion"], "0")
        self.assertEqual(query["num_iid"], "123")
        self.assertEqual(query["key"], "k")
        self.assertEqual(query["secret"], "s")

    def test_secret_omitted_when_unset(self):
        query = client._build_query({"num_iid": "1"}, Config(key="k"))
        self.assertNotIn("secret", query)

    def test_server_defaults_applied_when_call_does_not_override(self):
        config = Config(key="k", lang="en")
        query = client._build_query({"num_iid": "1"}, config)
        self.assertEqual(query["lang"], "en")
        query = client._build_query({"num_iid": "1", "lang": "ru"}, config)
        self.assertEqual(query["lang"], "ru")

    def test_booleans_become_one_zero(self):
        query = client._build_query({"a": True, "b": False}, Config(key="k"))
        self.assertEqual(query["a"], "1")
        self.assertNotIn("b", query)


class PathGuardTests(unittest.TestCase):
    def test_traversal_rejected(self):
        for bad in ("../../evil", "item_get/../x", "", "a b", "a;b"):
            with self.subTest(bad=bad), self.assertRaises(OneboundError):
                client.validate_segment(bad, "endpoint")

    def test_valid_segments_pass(self):
        for good in ("item_get", "1688", "taobao-global", "a.b", "x" * 50):
            self.assertEqual(client.validate_segment(f" {good} ", "x"), good)


class MissingKeyTests(unittest.TestCase):
    def test_call_without_key_explains_how_to_configure(self):
        with self.assertRaises(OneboundError) as ctx:
            call_api("taobao", "item_get", {"num_iid": "1"}, config=Config())
        message = str(ctx.exception)
        self.assertIn("ONEBOUND_KEY", message)
        self.assertIn("mcp.json", message)


class SuccessPathTests(unittest.TestCase):
    def test_data_and_meta_split(self):
        with patched([FakeResponse(200, envelope())]):
            result = call_api(
                "taobao", "item_get", {"num_iid": "974408101673"}, config=Config(key="k")
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["item"]["title"], "测试商品")
        self.assertEqual(result["meta"]["request_id"], "gw-abc123")
        self.assertIn("today:1", result["meta"]["api_info"])
        # Bookkeeping a model never needs should not survive.
        for key in ("server_memory", "client_ip", "last_id", "call_args"):
            self.assertNotIn(key, result["meta"])
            self.assertNotIn(key, result["data"])

    def test_url_and_params_reach_the_gateway(self):
        with patched([FakeResponse(200, envelope())]):
            call_api(
                "taobao",
                "item_get",
                {"num_iid": "974408101673"},
                config=Config(key="k", secret="s", base_url="http://gw.test"),
            )
        call = FakeClient.calls[0]
        self.assertEqual(call["url"], "http://gw.test/taobao/item_get/")
        self.assertEqual(call["params"]["key"], "k")
        self.assertEqual(call["params"]["num_iid"], "974408101673")

    def test_raw_mode_returns_untouched_envelope_without_noise(self):
        with patched([FakeResponse(200, envelope())]):
            result = call_api(
                "taobao",
                "item_get",
                {"num_iid": "1"},
                config=Config(key="k"),
                raw=True,
            )
        self.assertEqual(result["success"], 1)
        self.assertEqual(result["item"]["title"], "测试商品")
        self.assertNotIn("server_memory", result)
        self.assertNotIn("data", result)


class BudgetTests(unittest.TestCase):
    def test_oversized_result_is_shrunk_and_explained(self):
        with patched([FakeResponse(200, envelope(make_item(400)))]):
            result = call_api(
                "taobao",
                "item_get",
                {"num_iid": "1"},
                config=Config(key="k"),
                max_chars=3000,
            )
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False)), 3000)
        self.assertIn("_note", result)
        self.assertIn("item_imgs", result["_note"])
        # The small fields a model actually needs must survive.
        self.assertEqual(result["data"]["item"]["title"], "测试商品")
        self.assertEqual(result["data"]["item"]["price"], "129.00")

    def test_small_result_is_left_alone(self):
        with patched([FakeResponse(200, envelope())]):
            result = call_api(
                "taobao", "item_get", {"num_iid": "1"}, config=Config(key="k"), max_chars=60000
            )
        self.assertNotIn("_note", result)
        self.assertIn("item_imgs", result["data"]["item"])

    def test_zero_disables_the_budget(self):
        with patched([FakeResponse(200, envelope(make_item(400)))]):
            result = call_api(
                "taobao", "item_get", {"num_iid": "1"}, config=Config(key="k"), max_chars=0
            )
        self.assertIn("item_imgs", result["data"]["item"])

    def test_container_is_dropped_only_when_its_fields_are_not_eligible(self):
        # Scalar-only fields are never trimmed in stage 1, so stage 2 has to
        # give up the container itself rather than return an over-budget blob.
        result = {"ok": True, "data": {"item": {"a": 1, "b": 2, "c": 3}}, "meta": {"m": "n"}}
        client._enforce_budget(result, 70)
        self.assertNotIn("item", result["data"])
        self.assertIn("_note", result)

    def test_budget_degrades_with_a_note_instead_of_blowing_the_limit(self):
        # `meta` is irreducible bookkeeping, so the payload becomes a preview.
        result = {
            "ok": True,
            "data": {"item": {"a": 1}},
            "meta": {"huge": "x" * 5000},
        }
        client._enforce_budget(result, 50)
        self.assertIn("_preview", result["data"])
        self.assertIn("_note", result)

    def test_empty_data_is_a_noop(self):
        result = {"ok": True, "data": {}, "meta": {}}
        client._enforce_budget(result, 10)
        self.assertEqual(result["data"], {})
        self.assertNotIn("_note", result)


class ErrorEnvelopeTests(unittest.TestCase):
    def test_failure_raises_with_actionable_detail(self):
        with patched([FakeResponse(200, ERROR_ENVELOPE)]), self.assertRaises(
            OneboundError
        ) as ctx:
            call_api("taobao", "item_get", {"num_iid": "1"}, config=Config(key="k"))
        message = str(ctx.exception)
        self.assertEqual(ctx.exception.code, "4016")
        self.assertIn("接口已停用", message)
        self.assertIn("error_code=4016", message)
        self.assertIn("https://open.onebound.cn/help/api/taobao.item_get.html", message)
        self.assertIn("request_id=gw-err", message)
        # The pairing hint for this code must be present.
        self.assertIn("客服", message)

    def test_success_zero_is_treated_as_failure(self):
        body = json.dumps({"success": 0, "reason": "参数错误"})
        with patched([FakeResponse(200, body)]), self.assertRaises(OneboundError):
            call_api("taobao", "item_get", {}, config=Config(key="k"))

    def test_empty_body_is_reported_clearly(self):
        with patched([FakeResponse(200, "", "text/html")]), self.assertRaises(
            OneboundError
        ) as ctx:
            call_api("taobao", "item_get", {}, config=Config(key="k"))
        self.assertIn("空响应", str(ctx.exception))

    def test_non_json_body_is_reported_clearly(self):
        with patched([FakeResponse(200, "<html>502</html>", "text/html")]), self.assertRaises(
            OneboundError
        ) as ctx:
            call_api("taobao", "item_get", {}, config=Config(key="k"))
        self.assertIn("不是 JSON", str(ctx.exception))

    def test_http_error_status_is_reported(self):
        with patched([FakeResponse(403, "forbidden", "text/plain")]), self.assertRaises(
            OneboundError
        ) as ctx:
            call_api("taobao", "item_get", {}, config=Config(key="k"))
        self.assertIn("403", str(ctx.exception))


class RetryTests(unittest.TestCase):
    def setUp(self):
        self._sleep = mock.patch.object(client.time, "sleep")
        self._sleep.start()
        self.addCleanup(self._sleep.stop)

    def test_retries_connect_error_then_succeeds(self):
        script = [httpx.ConnectError("refused"), FakeResponse(200, envelope())]
        with patched(script):
            result = call_api("taobao", "item_get", {}, config=Config(key="k"))
        self.assertTrue(result["ok"])
        self.assertEqual(len(FakeClient.calls), 2)

    def test_retries_gateway_5xx_then_succeeds(self):
        script = [FakeResponse(503, "unavailable"), FakeResponse(200, envelope())]
        with patched(script):
            result = call_api("taobao", "item_get", {}, config=Config(key="k"))
        self.assertTrue(result["ok"])
        self.assertEqual(len(FakeClient.calls), 2)

    def test_gives_up_after_the_retry_budget(self):
        script = [httpx.ConnectError("refused")] * 3
        with patched(script), self.assertRaises(OneboundError) as ctx:
            call_api("taobao", "item_get", {}, config=Config(key="k"), retries=2)
        self.assertTrue(ctx.exception.retryable)
        self.assertEqual(len(FakeClient.calls), 3)

    def test_read_timeout_is_never_retried_because_it_may_be_billed(self):
        script = [httpx.ReadTimeout("slow")] * 3
        with patched(script), self.assertRaises(OneboundError) as ctx:
            call_api("taobao", "item_get", {}, config=Config(key="k"), retries=2)
        self.assertEqual(len(FakeClient.calls), 1)
        self.assertIn("可能已计费", str(ctx.exception))


class DocUrlTests(unittest.TestCase):
    def test_extracts_url_and_strips_trailing_punctuation(self):
        text = "见接口文档：https://open.onebound.cn/help/api/taobao.item_get.html。"
        self.assertEqual(
            client._extract_doc_url(text),
            "https://open.onebound.cn/help/api/taobao.item_get.html",
        )
        self.assertIsNone(client._extract_doc_url("无链接"))

    def test_falls_back_to_constructed_doc_url(self):
        body = json.dumps({"success": 0, "reason": "坏了", "error_code": "9999"})
        with patched([FakeResponse(200, body)]), self.assertRaises(OneboundError) as ctx:
            call_api("taobao", "item_search", {}, config=Config(key="k"))
        self.assertEqual(
            ctx.exception.doc_url, "https://open.onebound.cn/help/api/taobao.item_search.html"
        )


if __name__ == "__main__":
    unittest.main()
