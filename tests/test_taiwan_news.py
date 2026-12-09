import importlib
import json
import sys
import time
import types
import re
import unittest
from io import BytesIO
from unittest.mock import MagicMock, patch

from PIL import Image

from min_news_posterizer.taiwan_news import (
    DEFAULT_TAIWAN_FEED_ID,
    NewsItem,
    fetch_taiwan_news_items,
    format_news_digest,
    get_taiwan_feed_options,
    parse_feed_xml,
)


SAMPLE_RSS_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test Feed</title>
    <item>
      <title><![CDATA[\xe5\x8f\xb0\xe7\xa9\x8d\xe9\x9b\xbb\xe6\x96\xb0\xe5\xbb\xa0\xe5\x8b\x95\xe5\xb7\xa5 - \xe4\xb8\xad\xe5\xa4\xae\xe7\xa4\xbe CNA]]></title>
      <description><![CDATA[<p>\xe5\x8f\xb0\xe7\xa9\x8d\xe9\x9b\xbb\xe5\xae\xa3\xe5\xb8\x83\xe5\x9c\xa8\xe5\x8f\xb0\xe5\x8d\x97\xe6\x93\xb4\xe5\xbb\xba\xe5\x85\x88\xe9\x80\xb2\xe8\xa3\xbd\xe7\xa8\x8b\xe6\x96\xb0\xe5\xbb\xa0 &amp; \xe5\xa2\x9e\xe5\x8a\xa0\xe6\x8a\x95\xe8\xb3\x87\xe3\x80\x82</p>]]></description>
      <pubDate>Tue, 24 Nov 2026 08:00:00 GMT</pubDate>
    </item>
    <item>
      <title>\xe5\x9c\x8b\xe9\x9a\x9b\xe6\xb2\xb9\xe5\x83\xb9\xe9\x87\x8d\xe6\x8c\xab</title>
      <description>\xe5\x9c\x8b\xe9\x9a\x9b\xe6\xb2\xb9\xe5\x83\xb9\xe9\x87\x8d\xe6\x8c\xab</description>
    </item>
  </channel>
</rss>
"""

SAMPLE_ATOM_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>PTS News</title>
  <entry>
    <title>\xe5\x8f\xb0\xe7\xa9\x8d\xe9\x9b\xbb\xe6\x96\xb0\xe5\xbb\xa0\xe5\x8b\x95\xe5\xb7\xa5</title>
    <summary>\xe5\x85\xac\xe8\xa6\x96\xe5\xa0\xb1\xe5\xb0\x8e\xe5\x85\x88\xe9\x80\xb2\xe8\xa3\xbd\xe7\xa8\x8b\xe6\x96\xb0\xe5\xbb\xa0\xe9\x80\xb2\xe5\xba\xa6\xe3\x80\x82</summary>
    <updated>2026-11-24T08:30:00+08:00</updated>
  </entry>
  <entry>
    <title>\xe6\xb0\xa3\xe5\x80\x99\xe5\xb3\xb0\xe6\x9c\x83\xe9\x81\x94\xe6\x88\x90\xe6\xb8\x9b\xe7\xa2\xb3\xe6\x96\xb0\xe5\x85\xb1\xe8\xad\x98</title>
    <summary>\xe5\x90\x84\xe5\x9c\x8b\xe4\xbb\xa3\xe8\xa1\xa8\xe6\x89\xbf\xe8\xab\xbe\xe5\x8a\xa0\xe9\x80\x9f\xe8\x83\xbd\xe6\xba\x90\xe8\xbd\x89\xe5\x9e\x8b\xe3\x80\x82</summary>
    <updated>2026-11-24T07:00:00+08:00</updated>
  </entry>
</feed>
"""


def _load_plugin_module_with_stubs():
    """Import min_news_posterizer.min_news_posterizer with lightweight InkyPi stubs."""
    stub_modules = {}

    blueprints_pkg = types.ModuleType("blueprints")
    plugin_mod = types.ModuleType("blueprints.plugin")

    class _DummyBlueprint:
        def get(self, *_args, **_kwargs):
            return lambda fn: fn

        def post(self, *_args, **_kwargs):
            return lambda fn: fn

    plugin_mod.plugin_bp = _DummyBlueprint()
    stub_modules["blueprints"] = blueprints_pkg
    stub_modules["blueprints.plugin"] = plugin_mod

    plugins_pkg = types.ModuleType("plugins")
    base_pkg = types.ModuleType("plugins.base_plugin")
    base_mod = types.ModuleType("plugins.base_plugin.base_plugin")

    class _DummyBasePlugin:
        def __init__(self, config):
            self.config = config

        def generate_settings_template(self):
            return {}

    base_mod.BasePlugin = _DummyBasePlugin
    stub_modules["plugins"] = plugins_pkg
    stub_modules["plugins.base_plugin"] = base_pkg
    stub_modules["plugins.base_plugin.base_plugin"] = base_mod

    utils_pkg = types.ModuleType("utils")
    img_utils_mod = types.ModuleType("utils.image_utils")
    img_utils_mod.pad_image_blur = lambda img, dims: img.resize(dims)
    stub_modules["utils"] = utils_pkg
    stub_modules["utils.image_utils"] = img_utils_mod

    flask_mod = types.ModuleType("flask")
    flask_mod.abort = lambda code: (_ for _ in ()).throw(RuntimeError(f"abort {code}"))
    flask_mod.jsonify = lambda obj: obj
    flask_mod.request = MagicMock()
    stub_modules["flask"] = flask_mod

    dotenv_mod = types.ModuleType("dotenv")
    dotenv_mod.find_dotenv = lambda **_kwargs: ""
    dotenv_mod.load_dotenv = lambda **_kwargs: False
    stub_modules["dotenv"] = dotenv_mod

    if "requests" not in sys.modules:
        try:
            import requests as _real_requests  # noqa: F401
        except ImportError:
            req_mod = types.ModuleType("requests")

            class _HTTPError(Exception):
                pass

            class _Response:
                pass

            req_mod.HTTPError = _HTTPError
            req_mod.Response = _Response
            req_mod.get = MagicMock()
            req_mod.post = MagicMock()
            req_mod.head = MagicMock()
            stub_modules["requests"] = req_mod

    for name, mod in stub_modules.items():
        sys.modules.setdefault(name, mod)

    return importlib.import_module("min_news_posterizer.min_news_posterizer")


class TaiwanNewsTests(unittest.TestCase):
    def test_parse_rss_xml_cleans_html_and_redundant_summary(self):
        items = parse_feed_xml(SAMPLE_RSS_XML, source_name="中央社 CNA", limit=5)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].source, "中央社 CNA")
        self.assertIn("台積電新廠動工", items[0].title)
        self.assertEqual(items[0].summary, "台積電宣布在台南擴建先進製程新廠 & 增加投資。")
        self.assertEqual(items[1].title, "國際油價重挫")
        self.assertEqual(items[1].summary, "")

    def test_parse_atom_xml(self):
        items = parse_feed_xml(SAMPLE_ATOM_XML, source_name="公視新聞", limit=5)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].title, "台積電新廠動工")
        self.assertEqual(items[1].title, "氣候峰會達成減碳新共識")

    def test_fetch_deduplicates_and_tolerates_partial_failures(self):
        session = MagicMock()

        ok_atom = MagicMock()
        ok_atom.content = SAMPLE_ATOM_XML
        ok_atom.raise_for_status.return_value = None

        ok_rss = MagicMock()
        ok_rss.content = SAMPLE_RSS_XML
        ok_rss.raise_for_status.return_value = None

        session.get.side_effect = [
            ok_atom,
            RuntimeError("network timeout"),
            ok_rss,
            RuntimeError("404"),
            RuntimeError("503"),
        ]

        items, focus = fetch_taiwan_news_items(DEFAULT_TAIWAN_FEED_ID, session=session)
        titles = [item.title for item in items]
        # "台積電新廠動工" appears in both Atom and RSS (with publisher suffix) and should be deduplicated.
        self.assertEqual(len(items), 3)
        self.assertIn("台積電新廠動工", titles)
        self.assertIn("氣候峰會達成減碳新共識", titles)
        self.assertIn("國際油價重挫", titles)
        self.assertTrue(focus)

        digest = format_news_digest(items)
        self.assertIn("1. [公視新聞] 台積電新廠動工", digest)

    def test_custom_rss_requires_valid_url(self):
        with self.assertRaises(RuntimeError):
            fetch_taiwan_news_items("custom_rss", custom_rss_url="not-a-url")

    def test_feed_options_include_default_and_custom(self):
        ids = [opt["id"] for opt in get_taiwan_feed_options()]
        self.assertIn(DEFAULT_TAIWAN_FEED_ID, ids)
        self.assertIn("custom_rss", ids)


class PluginIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_plugin_module_with_stubs()

    def test_resolve_source_type_backward_compatibility(self):
        self.assertEqual(self.mod._resolve_source_type({}), "taiwan_rss")
        self.assertEqual(self.mod._resolve_source_type({"newspaperSlug": "ny_nyt"}), "newspaper")
        self.assertEqual(
            self.mod._resolve_source_type({"sourceType": "taiwan_rss", "newspaperSlug": "ny_nyt"}),
            "taiwan_rss",
        )
        self.assertEqual(self.mod._resolve_source_type({"sourceType": "newspaper"}), "newspaper")

    def setUp(self):
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = patch.object(self.mod, "LAST_SUCCESS_IMAGE", Path(self._tmp.name) / "last.png")
        patcher.start()
        self.addCleanup(patcher.stop)
        # Never touch the real refused-headline memory (the tests pass MagicMock device configs).
        self.refused_file = Path(self._tmp.name) / "refused.json"
        memory = patch.object(self.mod.NewspaperPoster, "_refused_path", staticmethod(lambda cfg: self.refused_file))
        memory.start()
        self.addCleanup(memory.stop)
        sleeper = patch.object(self.mod.time, "sleep")
        self.mock_sleep = sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_generate_image_taiwan_rss_end_to_end(self):
        plugin = self.mod.NewspaperPoster(config={})

        device_config = MagicMock()
        device_config.load_env_key.return_value = "test-api-key"
        device_config.get_config.return_value = "horizontal"
        device_config.get_resolution.return_value = (800, 480)

        fake_png = BytesIO()
        Image.new("RGB", (1024, 640), color=(20, 40, 80)).save(fake_png, format="PNG")
        fake_png_bytes = fake_png.getvalue()

        analysis_resp = MagicMock()
        analysis_resp.raise_for_status.return_value = None
        analysis_resp.json.return_value = {
            "aiRecord": {
                "aiRecordDetail": {
                    "resultObject": [
                        "HEADLINE: 台積電台南新廠動工\n"
                        "SUBHEAD: 擴大先進製程投資帶動供應鏈\n"
                        "SCENE: A stylized semiconductor cleanroom and modern factory skyline in Tainan with glowing silicon wafers."
                    ]
                }
            }
        }

        image_resp = MagicMock()
        image_resp.raise_for_status.return_value = None
        image_resp.json.return_value = {
            "aiRecord": {"temporaryUrl": "https://asset.1min.ai/mock-poster.png"}
        }

        download_resp = MagicMock()
        download_resp.raise_for_status.return_value = None
        download_resp.content = fake_png_bytes

        sample_items = [
            NewsItem(source="公視新聞", title="台積電新廠動工", summary="擴大先進製程投資"),
        ]

        with (
            patch.object(self.mod, "fetch_taiwan_news_items", return_value=(sample_items, "Taiwan news")),
            patch.object(self.mod.requests, "post", side_effect=[analysis_resp, image_resp]) as mock_post,
            patch.object(self.mod.requests, "get", return_value=download_resp),
        ):
            img = plugin.generate_image(
                {
                    "sourceType": "taiwan_rss",
                    "twNewsFeed": "tw_global_digest",
                    "vibe_id": "risograph",
                },
                device_config,
            )

        self.assertEqual(img.size, (800, 480))
        self.assertEqual(mock_post.call_count, 2)
        # First POST is text-only news analysis (no image attachments).
        first_payload = mock_post.call_args_list[0].kwargs["json"]
        self.assertNotIn("attachments", first_payload["promptObject"])
        self.assertIn("台積電新廠動工", first_payload["promptObject"]["prompt"])
        # Second POST is image generation with Traditional Chinese prompt rules.
        second_payload = mock_post.call_args_list[1].kwargs["json"]
        self.assertIn("台積電台南新廠動工", second_payload["promptObject"]["prompt"])
        self.assertIn("Traditional Chinese (Taiwan, 繁體中文)", second_payload["promptObject"]["prompt"])

    def test_parse_poster_text_handles_chinese_labels_numbering_and_multiline(self):
        plugin = self.mod.NewspaperPoster(config={})

        parsed_zh = plugin._parse_poster_text(
            "```\n"
            "1. 標題：央行維持利率不變\n"
            "2. 副標：考量通膨趨緩與出口動能穩健\n"
            "3. 場景：Central bank building in Taipei with financial charts\n"
            "```"
        )
        self.assertEqual(parsed_zh["headline"], "央行維持利率不變")
        self.assertEqual(parsed_zh["subhead"], "考量通膨趨緩與出口動能穩健")
        self.assertEqual(parsed_zh["scene"], "Central bank building in Taipei with financial charts")

        parsed_multiline = plugin._parse_poster_text(
            "HEADLINE:\n"
            "台積電先進封裝擴產\n"
            "SUBHEAD:\n"
            "AI晶片需求強勁帶動今年資本支出上調\n"
            "SCENE:\n"
            "Cleanroom engineers inspecting glowing wafers in a modern fab.\n"
        )
        self.assertEqual(parsed_multiline["headline"], "台積電先進封裝擴產")
        self.assertEqual(parsed_multiline["subhead"], "AI晶片需求強勁帶動今年資本支出上調")
        self.assertEqual(parsed_multiline["scene"], "Cleanroom engineers inspecting glowing wafers in a modern fab.")

    def test_looks_blocked_or_useless_allows_copyright_news_and_blocks_refusals(self):
        plugin = self.mod.NewspaperPoster(config={})

        valid_raw = (
            "HEADLINE: 歐盟通過AI版權新規\n"
            "SUBHEAD: 要求科技業揭露訓練資料來源\n"
            "SCENE: European parliament hall with glowing copyright symbol and server racks."
        )
        parsed = plugin._parse_poster_text(valid_raw)
        self.assertFalse(plugin._looks_blocked_or_useless(parsed, valid_raw))

        refusal_raw = "很抱歉，我無法協助處理這則新聞。"
        self.assertTrue(plugin._looks_blocked_or_useless(plugin._parse_poster_text(refusal_raw), refusal_raw))

    def test_analyze_news_feed_retries_once_on_empty_response(self):
        plugin = self.mod.NewspaperPoster(config={})
        device_config = MagicMock()
        device_config.load_env_key.return_value = "test-api-key"

        empty_resp = MagicMock()
        empty_resp.raise_for_status.return_value = None
        empty_resp.json.return_value = {"aiRecord": {"aiRecordDetail": {"resultObject": []}}}

        ok_resp = MagicMock()
        ok_resp.raise_for_status.return_value = None
        ok_resp.json.return_value = {
            "aiRecord": {
                "aiRecordDetail": {
                    "resultObject": [
                        "HEADLINE: 台灣出口連五月成長\n"
                        "SUBHEAD: AI伺服器需求推升科技業表現\n"
                        "SCENE: Cargo ships at Kaohsiung port with glowing circuit motifs."
                    ]
                }
            }
        }

        with patch.object(self.mod.requests, "post", side_effect=[empty_resp, ok_resp]) as mock_post:
            result = plugin.analyze_news_feed(
                news_digest="1. [公視新聞] 台灣出口連五月成長",
                focus="Taiwan news",
                model_id="gpt-6-luna",
                model_meta={"provider": "1min"},
                device_config=device_config,
            )

        self.assertIsNotNone(result)
        self.assertEqual(result["headline"], "台灣出口連五月成長")
        self.assertEqual(mock_post.call_count, 2)

    def test_generate_image_includes_failure_reason_when_analysis_fails(self):
        plugin = self.mod.NewspaperPoster(config={})
        device_config = MagicMock()
        device_config.load_env_key.return_value = "test-api-key"

        bad_resp = MagicMock()
        bad_resp.status_code = 400
        http_err = self.mod.requests.HTTPError("400 Client Error: Bad Request")
        http_err.response = bad_resp
        bad_resp.raise_for_status.side_effect = http_err
        bad_resp.json.return_value = {"errorCode": "MODERATION_BLOCKED"}

        sample_items = [NewsItem(source="公視新聞", title="測試新聞")]

        with (
            patch.object(self.mod, "fetch_taiwan_news_items", return_value=(sample_items, "Taiwan news")),
            patch.object(self.mod.requests, "post", return_value=bad_resp) as mock_post,
        ):
            with self.assertRaises(RuntimeError) as ctx:
                plugin.generate_image({"sourceType": "taiwan_rss"}, device_config)

        # Should not retry deterministic 400 errors (one call per model) and should expose the reason.
        self.assertEqual(mock_post.call_count, 2)
        self.assertEqual(
            [c.kwargs["json"]["model"] for c in mock_post.call_args_list],
            [self.mod.ANALYSIS_MODEL, self.mod.ANALYSIS_FALLBACK_MODEL],
        )
        self.assertIn("MODERATION_BLOCKED", str(ctx.exception))

    def _policy_resp(self):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {"aiRecord": {"status": "FAILURE", "model": "gpt-6-luna", "aiRecordDetail": {
            "resultObject": {"code": "OPEN_AI_CONTENT_POLICY_VIOLATION", "name": "ValidationError",
                             "message": "The input content may violate our content policy"}}}}
        return resp

    def _ok_resp(self):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {"aiRecord": {"aiRecordDetail": {"resultObject": [
            "HEADLINE: 台灣出口連五月成長\nSUBHEAD: AI伺服器需求推升科技業表現\n"
            "SCENE: Cargo ships at Kaohsiung port."]}}}
        return resp

    def _analyze(self, plugin, digest, post):
        device_config = MagicMock()
        device_config.load_env_key.return_value = "test-api-key"
        with patch.object(self.mod.requests, "post", side_effect=post):
            return plugin.analyze_news_feed(
                news_digest=digest, focus="Taiwan news", model_id="gpt-6-luna",
                model_meta={"provider": "1min"}, device_config=device_config,
            )

    def test_content_policy_refusal_is_not_resent_unchanged(self):
        plugin = self.mod.NewspaperPoster(config={})
        calls = []

        def post(url, **kw):
            calls.append(kw["json"]["promptObject"]["prompt"])
            return self._policy_resp()

        with self.assertLogs(self.mod.logger, level="WARNING") as logs:
            self.assertIsNone(self._analyze(plugin, "1. [A] bad", post))
        self.assertTrue(any("Refused headline: 1. [A] bad" in m for m in logs.output))
        self.assertEqual(len(calls), 1)  # single headline: nothing to split, no identical retries
        self.assertEqual(self.mock_sleep.call_count, 0)

    def _digest(self, n, bad=()):
        return "\n".join(f"{i}. [S] {'BAD ' if i in bad else ''}headline {i}" for i in range(1, n + 1))

    def _post_refusing_bad(self, calls):
        def post(url, **kw):
            prompt = kw["json"]["promptObject"]["prompt"]
            calls.append(prompt)
            return self._policy_resp() if "BAD" in prompt else self._ok_resp()
        return post

    def test_refused_headline_is_found_logged_and_left_out(self):
        plugin = self.mod.NewspaperPoster(config={})
        calls = []
        with self.assertLogs(self.mod.logger, level="WARNING") as logs:
            result = self._analyze(plugin, self._digest(22, bad={7}), self._post_refusing_bad(calls))

        self.assertEqual(result["headline"], "台灣出口連五月成長")
        refused_lines = [m for m in logs.output if "Refused headline:" in m]
        self.assertEqual(len(refused_lines), 1)
        self.assertIn("7. [S] BAD headline 7", refused_lines[0])
        # the answer comes from one call that contains every other headline
        final = calls[-1]
        self.assertNotIn("BAD", final)
        for i in (1, 6, 8, 22):
            self.assertIn(f"{i}. [S] headline {i}", final)
        self.assertLessEqual(len(calls) - 1, self.mod.POLICY_PROBE_BUDGET)

    def test_two_refused_headlines_are_both_found(self):
        plugin = self.mod.NewspaperPoster(config={})
        calls = []
        with self.assertLogs(self.mod.logger, level="WARNING") as logs:
            result = self._analyze(plugin, self._digest(12, bad={2, 11}), self._post_refusing_bad(calls))

        self.assertIsNotNone(result)
        refused = [m for m in logs.output if "Refused headline:" in m]
        self.assertEqual(len(refused), 2)
        self.assertNotIn("BAD", calls[-1])

    def test_finding_two_refused_headlines_in_28_still_analyzes_all_the_rest(self):
        """Real log: 28 headlines, #5 and #17 refused. The search used the whole budget and the
        poster was then made from 7 headlines instead of the other 26."""
        plugin = self.mod.NewspaperPoster(config={})
        calls = []
        with self.assertLogs(self.mod.logger, level="INFO") as logs:
            result = self._analyze(plugin, self._digest(28, bad={5, 17}), self._post_refusing_bad(calls))

        self.assertIsNotNone(result)
        final = calls[-1]
        self.assertNotIn("BAD", final)
        self.assertEqual(len(re.findall(r"^\d+\. \[S\] headline", final, re.M)), 26)
        self.assertTrue(any("Analysis succeeded with 26 of 28" in m for m in logs.output))
        self.assertLessEqual(len(calls) - 1, self.mod.POLICY_PROBE_BUDGET)

    def _models_called(self, calls_json):
        return [j["model"] for j in calls_json]

    def test_the_main_model_is_used_and_the_fallback_is_not_called_when_it_works(self):
        plugin = self.mod.NewspaperPoster(config={})
        sent = []

        def post(url, **kw):
            sent.append(kw["json"])
            return self._ok_resp()

        device_config = MagicMock()
        device_config.load_env_key.return_value = "test-api-key"
        with patch.object(self.mod.requests, "post", side_effect=post):
            result = plugin.analyze_news_with_fallback(self._digest(5), "Taiwan news", device_config)

        self.assertIsNotNone(result)
        self.assertEqual(self._models_called(sent), ["gpt-6-luna"])

    def _server_error_resp(self):
        resp = MagicMock()
        resp.status_code = 500
        err = self.mod.requests.HTTPError("500 Server Error")
        err.response = resp
        resp.raise_for_status.side_effect = err
        return resp

    def test_a_refusal_is_searched_with_the_main_model_and_the_fallback_is_not_needed(self):
        plugin = self.mod.NewspaperPoster(config={})
        result, sent = self._run_fallback(plugin, self._digest(28, bad={5, 17}))

        self.assertEqual(result["headline"], "台灣出口連五月成長")
        self.assertTrue(all(j["model"] == "gpt-6-luna" for j in sent))
        self.assertNotIn("BAD", sent[-1]["promptObject"]["prompt"])
        self.assertEqual(
            len(plugin._load_refused("gpt-6-luna", MagicMock())), 2)

    def test_the_fallback_searches_too_when_the_main_model_fails_otherwise(self):
        plugin = self.mod.NewspaperPoster(config={})
        sent = []

        def post(url, **kw):
            sent.append(kw["json"])
            if kw["json"]["model"] == "gpt-6-luna":
                return self._server_error_resp()
            return self._policy_resp() if "BAD" in kw["json"]["promptObject"]["prompt"] else self._ok_resp()

        device_config = MagicMock()
        device_config.load_env_key.return_value = "test-api-key"
        with patch.object(self.mod.requests, "post", side_effect=post):
            with self.assertLogs(self.mod.logger, level="WARNING") as logs:
                result = plugin.analyze_news_with_fallback(self._digest(12, bad={3}), "Taiwan news", device_config)

        self.assertIsNotNone(result)
        self.assertEqual(sent[0]["model"], "gpt-6-luna")
        self.assertTrue(any("trying gemini-3.1-flash-lite-preview" in m for m in logs.output))
        models = [j["model"] for j in sent]  # the 500s are retried, then the fallback takes over
        first_fallback = models.index("gemini-3.1-flash-lite-preview")
        self.assertTrue(all(m == "gpt-6-luna" for m in models[:first_fallback]))
        self.assertTrue(all(m == "gemini-3.1-flash-lite-preview" for m in models[first_fallback:]))
        self.assertEqual(len([m for m in logs.output if "Refused headline:" in m]), 1)
        self.assertNotIn("BAD", sent[-1]["promptObject"]["prompt"])
        self.assertEqual(len(plugin._load_refused("gemini-3.1-flash-lite-preview", MagicMock())), 1)

    def _run_fallback(self, plugin, digest):
        sent = []

        def post(url, **kw):
            sent.append(kw["json"])
            return self._policy_resp() if "BAD" in kw["json"]["promptObject"]["prompt"] else self._ok_resp()

        device_config = MagicMock()
        device_config.load_env_key.return_value = "test-api-key"
        with patch.object(self.mod.requests, "post", side_effect=post):
            result = plugin.analyze_news_with_fallback(digest, "Taiwan news", device_config)
        return result, sent

    def test_refused_headlines_are_remembered_and_not_probed_again(self):
        plugin = self.mod.NewspaperPoster(config={})
        _, first = self._run_fallback(plugin, self._digest(12, bad={3}))
        self.assertGreater(len(first), 2)  # the first run had to search
        self.assertTrue(self.refused_file.exists())

        # Next fetch: the same story, at a different position in the list.
        digest = "\n".join(f"{i}. [S] {'BAD ' if i == 9 else ''}headline {i if i != 9 else 3}" for i in range(1, 13))
        result, second = self._run_fallback(plugin, digest)
        self.assertIsNotNone(result)
        self.assertEqual([j["model"] for j in second], ["gpt-6-luna"])  # one call, no search
        self.assertNotIn("BAD", second[0]["promptObject"]["prompt"])

    def test_refused_headlines_are_remembered_per_model(self):
        plugin = self.mod.NewspaperPoster(config={})
        self._run_fallback(plugin, self._digest(12, bad={3}))
        self.assertEqual(list(json.loads(self.refused_file.read_text(encoding="utf-8"))), ["gpt-6-luna"])
        self.assertEqual(plugin._load_refused("gemini-3.1-flash-lite-preview", MagicMock()), {})

    def test_old_refusals_are_forgotten(self):
        plugin = self.mod.NewspaperPoster(config={})
        plugin._remember_refused("m", ["1. [S] BAD headline 3"], MagicMock())
        self.assertEqual(len(plugin._load_refused("m", MagicMock())), 1)
        with patch.object(self.mod.time, "time", return_value=time.time() + self.mod.REFUSED_TTL_SECONDS + 60):
            self.assertEqual(plugin._load_refused("m", MagicMock()), {})

    def test_a_broken_memory_file_does_not_break_the_analysis(self):
        plugin = self.mod.NewspaperPoster(config={})
        self.refused_file.write_text("not json", encoding="utf-8")
        result, _ = self._run_fallback(plugin, self._digest(12, bad={3}))
        self.assertIsNotNone(result)
        self.assertEqual(len(plugin._load_refused("gpt-6-luna", MagicMock())), 1)

    def test_when_every_headline_is_remembered_as_refused_the_whole_list_is_still_sent(self):
        plugin = self.mod.NewspaperPoster(config={})
        digest = self._digest(3)
        plugin._remember_refused("gpt-6-luna", digest.splitlines(), MagicMock())
        result, sent = self._run_fallback(plugin, digest)
        self.assertIsNotNone(result)
        self.assertIn("headline 1", sent[-1]["promptObject"]["prompt"])

    def test_the_analysis_prompt_is_short_and_carries_the_list(self):
        plugin = self.mod.NewspaperPoster(config={})
        sent = []

        def post(url, **kw):
            sent.append(kw["json"]["promptObject"]["prompt"])
            return self._ok_resp()

        device_config = MagicMock()
        device_config.load_env_key.return_value = "test-api-key"
        digest = "1. [S] headline one"
        with patch.object(self.mod.requests, "post", side_effect=post):
            plugin.analyze_news_feed(digest, "Taiwan news", self.mod.ANALYSIS_MODEL, self.mod.ONE_MIN_META, device_config)
        prompt = sent[0]
        self.assertTrue(prompt.endswith("新聞清單：\n" + digest + "\n"))
        for label in ("HEADLINE:", "SUBHEAD:", "SCENE:"):
            self.assertIn(label, prompt)
        self.assertLess(len(prompt) - len(digest), 400)

    def test_models_are_fixed_and_not_offered_in_the_settings_page(self):
        from pathlib import Path
        self.assertEqual(self.mod.ANALYSIS_MODEL, "gpt-6-luna")
        self.assertEqual(self.mod.IMAGE_MODEL, "gpt-image-2.5-flare")
        html = (Path(self.mod.__file__).parent / "settings.html").read_text(encoding="utf-8")
        for name in ("imageModel", "analysisModel", "image_models", "analysis_models"):
            self.assertNotIn(name, html)
        # a setting saved by an older version cannot change the model
        self.assertFalse(hasattr(self.mod, "_pick_model"))

    def test_everything_refused_gives_up_within_the_budget(self):
        plugin = self.mod.NewspaperPoster(config={})
        calls = []

        def post(url, **kw):
            calls.append(1)
            return self._policy_resp()

        with self.assertLogs(self.mod.logger, level="WARNING"):
            self.assertIsNone(self._analyze(plugin, self._digest(8, bad=set(range(1, 9))), post))
        self.assertLessEqual(len(calls), self.mod.POLICY_PROBE_BUDGET + 1)
        self.assertIn("content policy", plugin._last_analysis_error)

    def test_a_timeout_while_searching_uses_the_largest_accepted_part(self):
        plugin = self.mod.NewspaperPoster(config={})
        calls = []

        def post(url, **kw):
            calls.append(kw["json"]["promptObject"]["prompt"])
            n = len(calls)
            if n == 1:
                return self._policy_resp()      # whole list refused
            if n == 2:
                return self._ok_resp()          # first half accepted
            raise self.mod.requests.ConnectionError("timed out")  # second half: network error

        with self.assertLogs(self.mod.logger, level="WARNING") as logs:
            result = self._analyze(plugin, self._digest(8, bad={8}), post)

        self.assertEqual(result["headline"], "台灣出口連五月成長")  # from the accepted half
        # the half that could not be tested is not blamed
        self.assertFalse([m for m in logs.output if "Refused headline:" in m])

    def test_long_provider_error_pages_are_cut_in_the_log(self):
        resp = MagicMock()
        err = self.mod.requests.HTTPError("522 Server Error")
        resp.raise_for_status.side_effect = err
        resp.json.side_effect = ValueError("not json")
        resp.text = "<html>" + "x" * 5000 + "</html>"
        with self.assertRaises(RuntimeError) as ctx:
            self.mod._raise_for_1min_status(resp, "Taiwan news feed analysis failed")
        self.assertLess(len(str(ctx.exception)), 800)
        self.assertTrue(str(ctx.exception).endswith("…"))

    def _poster(self, color=(200, 30, 30)):
        return Image.new("RGB", (640, 1024), color)  # 2:3, like the generated poster

    def test_scale_to_fit_off_fills_the_screen_without_a_border(self):
        out = self.mod._fit_to_screen(self._poster(), (1200, 1600), {"padImage": "false"})
        self.assertEqual(out.size, (1200, 1600))
        for xy in ((0, 0), (1199, 0), (0, 1599), (1199, 1599), (600, 800)):
            self.assertEqual(out.getpixel(xy), (200, 30, 30))  # no blurred or coloured edge

    def test_scale_to_fit_on_with_a_colour_keeps_the_whole_poster(self):
        out = self.mod._fit_to_screen(
            self._poster(), (1200, 1600),
            {"padImage": "true", "backgroundOption": "color", "backgroundColor": "#0000ff"},
        )
        self.assertEqual(out.size, (1200, 1600))
        self.assertEqual(out.getpixel((5, 800)), (0, 0, 255))      # side border is the colour
        self.assertEqual(out.getpixel((600, 800)), (200, 30, 30))  # the poster is in the middle

    def test_scale_to_fit_on_with_blur_pads_with_the_poster_blurred(self):
        out = self.mod._fit_to_screen(
            self._poster(), (1200, 1600), {"padImage": "true", "backgroundOption": "blur"}
        )
        self.assertEqual(out.size, (1200, 1600))
        self.assertEqual(out.getpixel((600, 800)), (200, 30, 30))

    def test_missing_pad_setting_means_off(self):
        out = self.mod._fit_to_screen(self._poster(), (1200, 1600), {})
        self.assertEqual(out.getpixel((0, 0)), (200, 30, 30))

    def test_the_settings_page_sends_false_when_the_toggle_is_off(self):
        """The hidden "false" must precede the checkbox, and the checkbox must carry "true"
        (a form's last value wins), or the toggle could never be turned off."""
        import re
        from pathlib import Path
        html = (Path(self.mod.__file__).parent / "settings.html").read_text(encoding="utf-8")
        hidden = re.search(r'<input[^>]*type="hidden"[^>]*name="padImage"[^>]*value="(\w+)"', html)
        box = re.search(r'<input[^>]*type="checkbox"[^>]*name="padImage"[^>]*value="(\w+)"', html)
        self.assertEqual(hidden.group(1), "false")
        self.assertEqual(box.group(1), "true")
        self.assertLess(hidden.start(), box.start())

    def test_analyze_news_feed_backs_off_between_retries(self):
        plugin = self.mod.NewspaperPoster(config={})
        device_config = MagicMock()
        device_config.load_env_key.return_value = "test-api-key"

        empty_resp = MagicMock()
        empty_resp.raise_for_status.return_value = None
        empty_resp.json.return_value = {"aiRecord": {"aiRecordDetail": {"resultObject": []}}}

        with patch.object(self.mod.requests, "post", return_value=empty_resp) as mock_post:
            result = plugin.analyze_news_feed(
                news_digest="1. [公視新聞] 測試",
                focus="Taiwan news",
                model_id="gpt-6-luna",
                model_meta={"provider": "1min"},
                device_config=device_config,
            )

        self.assertIsNone(result)
        self.assertEqual(mock_post.call_count, 3)
        self.assertEqual([c.args[0] for c in self.mock_sleep.call_args_list], [2, 6])

    def test_empty_response_log_shows_record_detail(self):
        payload = {"aiRecord": {"teamUser": {"userName": "x" * 2000}, "status": "SUCCESS",
                                "aiRecordDetail": {"resultObject": []}}}
        summary = self.mod._summarize_1min_payload(payload)
        self.assertIn("SUCCESS", summary)
        self.assertIn("resultObject", summary)
        self.assertNotIn("userName", summary)

    def test_failure_log_survives_long_prompt(self):
        payload = {"aiRecord": {"status": "FAILURE", "model": "gpt-6-luna",
                                "aiRecordDetail": {"promptObject": {"prompt": "新聞" * 3000},
                                                   "resultObject": ["quota exceeded"]}}}
        summary = self.mod._summarize_1min_payload(payload)
        self.assertIn("FAILURE", summary)
        self.assertIn("quota exceeded", summary)

    def test_generate_image_reuses_last_success_when_generation_fails(self):
        plugin = self.mod.NewspaperPoster(config={})
        device_config = MagicMock()
        device_config.load_env_key.return_value = "test-api-key"

        good = Image.new("RGB", (800, 480), color=(10, 20, 30))
        with patch.object(plugin, "_generate_image_impl", return_value=good):
            plugin.generate_image({}, device_config)

        with patch.object(plugin, "_generate_image_impl", side_effect=RuntimeError("boom")):
            img = plugin.generate_image({}, device_config)
        self.assertEqual(img.size, (800, 480))
        self.assertEqual(img.getpixel((0, 0)), (10, 20, 30))

    def _config_with_image_dir(self, path):
        cfg = MagicMock()
        cfg.plugin_image_dir = str(path)
        return cfg

    def test_last_success_is_kept_in_the_plugin_image_dir(self):
        from pathlib import Path
        plugin = self.mod.NewspaperPoster(config={})
        image_dir = Path(self._tmp.name) / "plugin-images"  # does not exist yet
        cfg = self._config_with_image_dir(image_dir)
        good = Image.new("RGB", (800, 480), color=(10, 20, 30))
        with patch.object(plugin, "_generate_image_impl", return_value=good):
            plugin.generate_image({}, cfg)
        self.assertTrue((image_dir / self.mod.LAST_SUCCESS_NAME).exists())
        self.assertFalse((Path(self._tmp.name) / "last.png").exists())

    def test_last_success_survives_a_new_plugin_instance_after_a_failure(self):
        """A restart or rebuild keeps the host's image dir, so the poster is still there."""
        from pathlib import Path
        cfg = self._config_with_image_dir(Path(self._tmp.name) / "plugin-images")
        good = Image.new("RGB", (800, 480), color=(10, 20, 30))
        first = self.mod.NewspaperPoster(config={})
        with patch.object(first, "_generate_image_impl", return_value=good):
            first.generate_image({}, cfg)
        second = self.mod.NewspaperPoster(config={})
        with patch.object(second, "_generate_image_impl", side_effect=RuntimeError("boom")):
            img = second.generate_image({}, cfg)
        self.assertEqual(img.getpixel((0, 0)), (10, 20, 30))

    def test_poster_saved_at_the_old_location_is_still_reused(self):
        from pathlib import Path
        old = Path(self._tmp.name) / "last.png"
        Image.new("RGB", (800, 480), color=(1, 2, 3)).save(old)
        cfg = self._config_with_image_dir(Path(self._tmp.name) / "plugin-images")
        plugin = self.mod.NewspaperPoster(config={})
        with patch.object(plugin, "_generate_image_impl", side_effect=RuntimeError("boom")):
            img = plugin.generate_image({}, cfg)
        self.assertEqual(img.getpixel((0, 0)), (1, 2, 3))

    def test_generate_image_raises_when_no_previous_success(self):
        plugin = self.mod.NewspaperPoster(config={})
        with patch.object(plugin, "_generate_image_impl", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                plugin.generate_image({}, MagicMock())

    def test_generate_1min_image_logs_original_prompt_when_rejected(self):
        plugin = self.mod.NewspaperPoster(config={})
        device_config = MagicMock()
        device_config.load_env_key.return_value = "test-api-key"
        device_config.get_config.return_value = "horizontal"
        device_config.get_resolution.return_value = (800, 480)

        rejected_resp = MagicMock()
        rejected_resp.status_code = 400
        http_err = self.mod.requests.HTTPError("400 Client Error: Bad Request")
        http_err.response = rejected_resp
        rejected_resp.raise_for_status.side_effect = http_err
        rejected_resp.json.return_value = {
            "errorCode": "MODERATION_BLOCKED",
            "message": "Your request was blocked by our moderation system.",
        }

        original_prompt = 'NEWS POSTER SCENE: Parliament debate in Taipei.\n1. Headline: "國會審議新法案"'

        with (
            patch.object(self.mod.requests, "post", return_value=rejected_resp),
            self.assertLogs(self.mod.logger.name, level="ERROR") as log_ctx,
        ):
            with self.assertRaises(RuntimeError) as ctx:
                plugin.generate_1min_image(original_prompt, {"imageModel": "gpt-image-2.5-flare"}, device_config)

        self.assertIn("MODERATION_BLOCKED", str(ctx.exception))
        joined_logs = "\n".join(log_ctx.output)
        self.assertIn("ORIGINAL IMAGE PROMPT", joined_logs)
        self.assertIn(original_prompt, joined_logs)


if __name__ == "__main__":
    unittest.main()
