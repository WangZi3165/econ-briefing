"""离线集成测试：用 fixtures 里的真实响应跑通采集 → 摘要 → 渲染 → 推送。

运行：
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from econbot import collect, config, deliver, http, render, store, summarize  # noqa: E402
from econbot.fixtures import FixtureTransport  # noqa: E402

FIXTURE = os.path.join(ROOT, "fixtures", "demo_payloads.json")


class BaseCase(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(os.path.join(ROOT, "config.json"))
        http.set_transport(FixtureTransport(FIXTURE))
        self._env_backup = dict(os.environ)
        for key in list(os.environ):
            if key.startswith(("LLM_", "SMTP_", "MAIL_", "FEISHU_", "WECOM_", "DINGTALK_", "PAGES_")):
                os.environ.pop(key, None)
        self._env_backup.pop("OPENAI_API_KEY", None)
        os.environ.pop("OPENAI_API_KEY", None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env_backup)
        http.set_transport(http.UrllibTransport())

    def snapshot(self):
        return collect.collect_all(self.cfg)


class TestCollect(BaseCase):
    def test_quotes(self):
        quotes = collect.fetch_quotes(self.cfg)
        self.assertGreaterEqual(len(quotes), 15)
        sse = next(q for q in quotes if q.label == "上证指数")
        self.assertAlmostEqual(sse.value, 3629.10, places=2)
        self.assertAlmostEqual(sse.change_pct or 0, -0.65, places=2)

        gold = next(q for q in quotes if q.label == "COMEX黄金")
        self.assertAlmostEqual(gold.value, 3752.1, places=1)

        usdcnh = next(q for q in quotes if "人民币" in q.label)
        self.assertAlmostEqual(usdcnh.value, 6.6816, places=4)
        self.assertEqual(usdcnh.decimals, 4)

    def test_quotes_fallback_to_sina(self):
        """东方财富行情域名不可用时，自动改用新浪行情。"""

        class NoEastmoney(http.Transport):
            def get_text(self, url, timeout=12, headers=None, encoding=None):
                if "ulist.np" in url:
                    raise RuntimeError("blocked")
                return FixtureTransport(FIXTURE).get_text(
                    url, timeout=timeout, headers=headers, encoding=encoding
                )

        http.set_transport(NoEastmoney())
        quotes = collect.fetch_quotes(self.cfg)
        by_label = {q.label: q for q in quotes}

        self.assertAlmostEqual(by_label["上证指数"].value, 3629.0979, places=2)
        self.assertAlmostEqual(by_label["上证指数"].change_pct, -0.65, places=2)
        self.assertAlmostEqual(by_label["恒生指数"].value, 22227.41, places=2)
        self.assertAlmostEqual(by_label["标普500"].change_pct, -2.91, places=2)
        # 汇率和商品是实时跳动的，只校验数量级与缩放是否正确
        self.assertTrue(6.5 < by_label["美元兑离岸人民币"].value < 6.9)
        self.assertTrue(5.2 < by_label["COMEX铜"].value < 5.8)
        self.assertTrue(3600 < by_label["COMEX黄金"].value < 3900)
        self.assertTrue(90 < by_label["美元指数"].value < 120)
        self.assertEqual(len(quotes), 16)

    def test_china_macro(self):
        items = collect.fetch_china_macro(self.cfg)
        self.assertEqual(len(items), 4)
        cpi = next(i for i in items if "CPI" in i.label)
        self.assertAlmostEqual(cpi.value, 0.6, places=2)
        self.assertEqual(cpi.period, "2026年11月")
        self.assertAlmostEqual(cpi.change() or 0, -0.1, places=2)

    def test_us_macro(self):
        items = collect.fetch_us_macro(self.cfg)
        self.assertEqual(len(items), len(self.cfg["us_macro"]))
        ten = next(i for i in items if "10年" in i.label)
        self.assertAlmostEqual(ten.value, 4.12, places=2)
        self.assertAlmostEqual((ten.change() or 0) * 100, 2, places=0)

        cpi = next(i for i in items if "CPI" in i.label)
        self.assertAlmostEqual(cpi.value, 1.73, places=1)

        payroll = next(i for i in items if "非农" in i.label)
        self.assertAlmostEqual(payroll.value, 10.0, places=1)

    def test_us_macro_treasury_fallback(self):
        """FRED 不通时，10 年期国债收益率改用美国财政部数据。"""

        class NoFred(http.Transport):
            def get_text(self, url, timeout=12, headers=None, encoding=None):
                if "fredgraph.csv" in url:
                    raise RuntimeError("blocked")
                return FixtureTransport(FIXTURE).get_text(
                    url, timeout=timeout, headers=headers, encoding=encoding
                )

        http.set_transport(NoFred())
        items = collect.fetch_us_macro(self.cfg)
        ten = next(i for i in items if "10年" in i.label)
        self.assertEqual(ten.source, "美国财政部")
        self.assertAlmostEqual(ten.value, 4.93, places=2)
        self.assertAlmostEqual((ten.change() or 0) * 100, 1, places=0)
        self.assertEqual(ten.period, "2026-12-10")
        # 其它指标没有替补源，仍然缺失
        self.assertLess(len(items), len(self.cfg["us_macro"]))

    def test_sectors(self):
        sectors = collect.fetch_sectors(self.cfg)
        gainers = [s for s in sectors if s.kind == "领涨"]
        losers = [s for s in sectors if s.kind == "领跌"]
        self.assertEqual(len(gainers), 4)
        self.assertEqual(len(losers), 3)
        self.assertEqual(gainers[0].name, "其他养殖")
        self.assertAlmostEqual(gainers[0].change_pct, 8.46, places=2)
        self.assertAlmostEqual(gainers[0].net_inflow_yi or 0, 0.95, places=2)
        self.assertTrue(all(s.change_pct < 0 for s in losers))

    def test_people_news(self):
        _, people = collect.fetch_news_bundle(self.cfg)
        self.assertTrue(people)
        self.assertLessEqual(len(people), 3)
        keys = self.cfg["people_keywords"]
        for item in people:
            self.assertTrue(any(k in item.title + item.summary for k in keys))

    def test_news(self):
        news = collect.fetch_news(self.cfg)
        self.assertLessEqual(len(news), self.cfg["max_news"])
        self.assertGreaterEqual(len(news), 5)
        titles = [n.title for n in news]
        self.assertEqual(len(titles), len(set(titles)))
        self.assertTrue(any("国常会" in t for t in titles))
        self.assertTrue(all(n.url.startswith("http") for n in news))
        # 中国相关新闻排在前面
        self.assertEqual(news[0].tag, "中国")

    def test_failed_source_is_isolated(self):
        """把三个新闻源全部弄挂，其它板块仍然要有数据。"""
        class Broken(http.Transport):
            def get_text(self, url, timeout=12, headers=None, encoding=None):
                if any(k in url for k in ("getNewsByColumns", "feed.mix.sina", "news.google.com")):
                    raise RuntimeError("boom")
                return FixtureTransport(FIXTURE).get_text(url, timeout)

        http.set_transport(Broken())
        snap = collect.collect_all(self.cfg)
        self.assertEqual(snap.news, [])
        self.assertTrue(snap.quotes)
        self.assertTrue(snap.china)

    def test_fallback_to_previous_snapshot(self):
        previous = self.snapshot()

        class Dead(http.Transport):
            def get_text(self, url, timeout=12, headers=None, encoding=None):
                raise RuntimeError("offline")

        http.set_transport(Dead())
        snap = collect.collect_all(self.cfg, previous)
        self.assertTrue(snap.quotes)
        self.assertTrue(snap.china)
        self.assertTrue(snap.us)
        self.assertTrue(any("沿用上次" in w for w in snap.warnings))


class TestSummarize(BaseCase):
    def test_rules_fallback_without_key(self):
        snap = self.snapshot()
        briefing = summarize.summarize(snap, self.cfg)
        self.assertEqual(briefing.generated_by, "rules")
        self.assertIn("美股", briefing.headline)
        self.assertGreaterEqual(len(briefing.key_points), 3)
        self.assertGreater(len(briefing.market_read), 30)
        self.assertGreater(len(briefing.conclusion), 30)
        self.assertIn("综合看", briefing.conclusion)
        self.assertTrue(briefing.watch_today)

    def test_llm_failure_falls_back(self):
        os.environ["LLM_API_KEY"] = "test-key"
        os.environ["LLM_BASE_URL"] = "http://127.0.0.1:9/v1"  # 必然连不上
        snap = self.snapshot()
        briefing = summarize.summarize(snap, self.cfg)
        self.assertEqual(briefing.generated_by, "rules")


class TestRender(BaseCase):
    def setUp(self):
        super().setUp()
        self.snap = self.snapshot()
        self.briefing = summarize.summarize(self.snap, self.cfg)

    def test_markdown(self):
        md = render.render_markdown(self.snap, self.briefing, "每日经济形势简报")
        self.assertIn("## 核心要点", md)
        self.assertIn("上证指数 3,629.10", md)
        self.assertIn("## 行业板块", md)
        self.assertIn("## 大佬动态", md)
        self.assertIn("不构成任何投资建议", md)
        self.assertNotIn("（）", md)

    def test_html(self):
        page = render.render_html(self.snap, self.briefing, "每日经济形势简报")
        self.assertTrue(page.startswith("<!DOCTYPE html>"))
        self.assertIn("viewport", page)
        self.assertIn("上证指数", page)
        self.assertIn("行业产业", page)
        self.assertIn("大佬动态", page)
        self.assertIn("class=\"c down\"", page)  # 下跌用绿色
        self.assertNotIn("None", page)
        self.assertEqual(page.count("<table>"), page.count("</table>"))

    def test_email_html(self):
        page = render.render_email_html(self.snap, self.briefing, "每日经济形势简报")
        self.assertIn("style=", page)
        self.assertIn("核心要点", page)
        self.assertNotIn("<style>", page)  # 邮件里不放 style 标签

    def test_webhook_text(self):
        text = render.render_webhook(self.snap, self.briefing, "每日经济形势简报")
        self.assertIn("**核心要点**", text)
        self.assertIn("上证指数", text)

    def test_html_escapes_user_content(self):
        self.snap.news[0].title = "<script>alert(1)</script>"
        page = render.render_html(self.snap, self.briefing, "每日经济形势简报")
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)


class TestStorage(BaseCase):
    def test_roundtrip(self):
        snap = self.snapshot()
        data = store.snapshot_to_dict(snap)
        again = store.snapshot_from_dict(json.loads(json.dumps(data)))
        self.assertEqual(len(again.quotes), len(snap.quotes))
        self.assertEqual(again.quotes[0].label, snap.quotes[0].label)
        self.assertEqual(again.china[0].period, snap.china[0].period)


class _Capturing(BaseHTTPRequestHandler):
    received = []

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8")
        type(self).received.append(json.loads(body))
        payload = json.dumps({"code": 0, "errcode": 0, "errmsg": "ok"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class TestDelivery(BaseCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Capturing)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        super().setUp()
        _Capturing.received.clear()
        self.base = f"http://127.0.0.1:{self.port}/hook"

    def test_feishu_card(self):
        os.environ["FEISHU_WEBHOOK"] = self.base
        deliver.send_feishu("**要点**\n- 测试", "简报标题")
        payload = _Capturing.received[-1]
        self.assertEqual(payload["msg_type"], "interactive")
        self.assertIn("测试", payload["card"]["elements"][0]["text"]["content"])

    def test_wecom_markdown(self):
        os.environ["WECOM_WEBHOOK"] = self.base
        deliver.send_wecom("长文本" * 2000)
        payload = _Capturing.received[-1]
        self.assertEqual(payload["msgtype"], "markdown")
        content = payload["markdown"]["content"]
        self.assertLessEqual(len(content.encode("utf-8")), 4096)
        self.assertIn("内容较长", content)

    def test_dingtalk_with_secret(self):
        os.environ["DINGTALK_WEBHOOK"] = self.base
        os.environ["DINGTALK_SECRET"] = "SEC123"
        deliver.send_dingtalk("- 一条要点", "标题")
        payload = _Capturing.received[-1]
        self.assertEqual(payload["msgtype"], "markdown")
        self.assertIn("一条要点", payload["markdown"]["text"])

    def test_deliver_skips_unconfigured(self):
        results = deliver.deliver("t", "<p>x</p>", "x", "text", "t")
        self.assertTrue(any("未配置" in r for r in results))


if __name__ == "__main__":
    unittest.main(verbosity=2)
