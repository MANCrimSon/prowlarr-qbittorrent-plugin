import datetime
import json
import os
import sys
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

# Add current directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import prowlarr
from prowlarr import _parse_iso_date, _get_browser_user_agent, _ProxyManager


class TestProwlarrPlugin(unittest.TestCase):
    def test_parse_iso_date(self):
        # UTC with Z
        ts1 = _parse_iso_date("2024-03-15T12:00:00Z")
        self.assertGreater(ts1, 0)
        dt1 = datetime.datetime.fromtimestamp(ts1, tz=datetime.timezone.utc)
        self.assertEqual(dt1.year, 2024)
        self.assertEqual(dt1.month, 3)
        self.assertEqual(dt1.day, 15)
        self.assertEqual(dt1.hour, 12)

        # With milliseconds and Z
        ts2 = _parse_iso_date("2024-03-15T12:00:00.123456Z")
        self.assertEqual(ts1, ts2)

        # With timezone offset
        ts3 = _parse_iso_date("2024-03-15T15:00:00+03:00")
        self.assertEqual(ts1, ts3)

        # Python 3.10 compatibility: 1-digit and 7-digit (.NET) fractional seconds
        ts4 = _parse_iso_date("2024-03-15T12:00:00.1234567Z")
        self.assertEqual(ts1, ts4)
        ts5 = _parse_iso_date("2024-03-15T12:00:00.5Z")
        self.assertEqual(ts1, ts5)

        # Empty or invalid dates
        self.assertEqual(_parse_iso_date(None), -1)
        self.assertEqual(_parse_iso_date(""), -1)
        self.assertEqual(_parse_iso_date("invalid-date-string"), -1)

    def test_get_browser_user_agent(self):
        ua = _get_browser_user_agent()
        self.assertTrue(ua.startswith("Mozilla/5.0"))
        self.assertIn("Firefox/", ua)

    def test_escape_pipe(self):
        engine = prowlarr.prowlarr()
        sample = {
            'name': 'Movie | 2024 | 1080p | Remux',
            'desc_link': 'https://example.com/item?a=1|2',
            'seeds': 10,
            'size': '1024 B'
        }
        escaped = engine.escape_pipe(sample)
        self.assertEqual(escaped['name'], 'Movie %7C 2024 %7C 1080p %7C Remux')
        self.assertEqual(escaped['desc_link'], 'https://example.com/item?a=1%7C2')
        self.assertEqual(escaped['seeds'], 10)

    @patch('prowlarr.prowlarr.get_response')
    def test_search_results_mapping(self, mock_get_response):
        mock_releases = [
            {
                "guid": "guid-123",
                "title": "Ubuntu 24.04 LTS Desktop",
                "size": 6000000000,
                "indexer": "RuTracker",
                "indexerFlags": ["G_Freeleech"],
                "publishDate": "2024-04-25T10:00:00Z",
                "downloadUrl": "http://127.0.0.1:9696/download/123",
                "magnetUrl": "magnet:?xt=urn:btih:ubuntu123",
                "infoUrl": "https://rutracker.org/forum/viewtopic.php?t=123",
                "seeders": 150,
                "leechers": 10,
                "protocol": "torrent"
            },
            {
                "guid": "guid-usenet",
                "title": "Ubuntu Usenet Release",
                "size": 5000000000,
                "indexer": "NZBGeek",
                "publishDate": "2024-04-25T10:00:00Z",
                "downloadUrl": "http://127.0.0.1:9696/download/nzb",
                "protocol": "usenet"
            }
        ]
        mock_get_response.return_value = json.dumps(mock_releases)

        engine = prowlarr.prowlarr()
        engine.api_key = "valid_test_key"
        engine.multithreaded = False
        engine.show_flags = True
        engine.filter_usenet = True

        captured_results = []
        engine.pretty_printer_thread_safe = lambda res: captured_results.append(res)

        engine.search("ubuntu", "all")

        # Usenet release should be skipped, leaving 1 result
        self.assertEqual(len(captured_results), 1)
        res = captured_results[0]

        # Check Freeleech flag before tracker at the end
        self.assertTrue(res['name'].endswith("[RuTracker]"))
        self.assertEqual(res['name'], "Ubuntu 24.04 LTS Desktop [Freeleech] [RuTracker]")

        # Check magnet preference
        self.assertEqual(res['link'], "magnet:?xt=urn:btih:ubuntu123")
        self.assertEqual(res['size'], "6000000000 B")
        self.assertEqual(res['seeds'], 150)
        self.assertEqual(res['leech'], 10)
        self.assertEqual(res['desc_link'], "https://rutracker.org/forum/viewtopic.php?t=123")
        self.assertGreater(res['pub_date'], 0)

    @patch('prowlarr.prowlarr.get_response')
    def test_books_category_requests_newznab_books(self, mock_get_response):
        # Newznab: 7000 is Books, 8000 is Other
        mock_get_response.return_value = json.dumps([])
        engine = prowlarr.prowlarr()
        engine.api_key = "valid_test_key"
        engine.multithreaded = False
        engine.search("sunrise on the reaping", "books")
        url = mock_get_response.call_args[0][0]
        self.assertIn("categories=7000", url)
        self.assertNotIn("categories=8000", url)

    @patch('prowlarr.prowlarr.get_response')
    def test_unconfigured_api_key(self, mock_get_response):
        engine = prowlarr.prowlarr()
        engine.api_key = "YOUR_API_KEY_HERE"

        captured_errors = []
        engine.pretty_printer_thread_safe = lambda res: captured_errors.append(res)

        engine.search("test")
        self.assertEqual(len(captured_errors), 1)
        self.assertIn("API key is not configured", captured_errors[0]['name'])

    @patch('prowlarr.prowlarr.get_response')
    def test_multiline_title_sanitization(self, mock_get_response):
        raw_multiline = "CONTROL Resonant\n\nRemedy Entertainment\r\n\tРейтинг\n0.0\n\n2020\r\nОткрыть игру [2020]"
        mock_releases = [{
            "guid": "guid-multi",
            "title": raw_multiline,
            "size": 100000,
            "indexer": "Byrutop",
            "indexerFlags": ["Freeleech"],
            "publishDate": "2024-04-25T10:00:00Z",
            "downloadUrl": "http://127.0.0.1:9696/download/multi",
            "protocol": "torrent"
        }]
        mock_get_response.return_value = json.dumps(mock_releases)

        engine = prowlarr.prowlarr()
        engine.api_key = "valid_key"
        engine.multithreaded = False
        captured = []
        engine.pretty_printer_thread_safe = lambda res: captured.append(res)
        engine.search("control")

        self.assertEqual(len(captured), 1)
        name = captured[0]['name']
        self.assertNotIn('\n', name)
        self.assertNotIn('\r', name)
        self.assertNotIn('\t', name)
        self.assertIn("CONTROL Resonant Remedy Entertainment Рейтинг 0.0 2020 Открыть игру [2020] [Freeleech] [Byrutop]", name)

    def test_proxy_manager(self):
        pm = _ProxyManager()
        os.environ['http_proxy'] = 'http://testproxy:8080'
        os.environ['https_proxy'] = 'http://testproxy:8080'

        pm.enable_proxy(False)
        self.assertNotIn('http_proxy', os.environ)
        self.assertNotIn('https_proxy', os.environ)

        pm.enable_proxy(True)
        self.assertEqual(os.environ.get('http_proxy'), 'http://testproxy:8080')
        self.assertEqual(os.environ.get('https_proxy'), 'http://testproxy:8080')

        # Clean up
        pm.enable_proxy(False)


    def test_novaprinter_integration(self):
        import tests.novaprinter as mock_nova
        import tests.helpers as mock_helpers

        with patch.object(prowlarr, 'prettyPrinter', mock_nova.prettyPrinter), \
             patch.object(prowlarr, 'helpers', mock_helpers):

            mock_release = [{
                "guid": "guid-789",
                "title": "Interstellar (2014) BDRip 1080p | D",
                "size": 15000000000,
                "indexer": "KinoZal",
                "indexerFlags": ["Freeleech"],
                "publishDate": "2024-05-01T14:30:00Z",
                "downloadUrl": "http://127.0.0.1:9696/download/789",
                "magnetUrl": "magnet:?xt=urn:btih:interstellar789",
                "infoUrl": "https://kinozal.tv/details.php?id=789",
                "seeders": 42,
                "leechers": 5,
                "protocol": "torrent"
            }]

            engine = prowlarr.prowlarr()
            engine.api_key = "test_key"
            engine.multithreaded = False
            engine.get_response = MagicMock(return_value=json.dumps(mock_release))

            mock_nova.captured_output.clear()
            engine.search("Interstellar", "movies")

            self.assertEqual(len(mock_nova.captured_output), 1)
            raw_line = mock_nova.captured_output[0]
            parts = raw_line.split('|')
            self.assertEqual(len(parts), 8, f"Expected exactly 8 fields in nova output, got {len(parts)}: {raw_line}")

            link, quoted_name, size_str, seeds, leech, engine_url, desc_link, pub_date = parts
            self.assertEqual(link, "magnet:?xt=urn:btih:interstellar789")
            # The pipe in title should have been escaped before quoting or handled safely
            self.assertIn("Interstellar", quoted_name)
            self.assertEqual(size_str, "15000000000")
            self.assertEqual(seeds, "42")
            self.assertEqual(leech, "5")
            self.assertEqual(engine_url, "http://127.0.0.1:9696")
            self.assertEqual(desc_link, "https://kinozal.tv/details.php?id=789")
            self.assertTrue(int(pub_date) > 0)

    def test_http_401_diagnostics(self):
        import io
        engine = prowlarr.prowlarr()
        engine.api_key = "wrong_key"

        http_err = urllib.error.HTTPError("http://127.0.0.1:9696", 401, "Unauthorized", {}, io.BytesIO(b""))
        with patch('urllib.request.OpenerDirector.open', side_effect=http_err):
            res = engine.get_response("http://127.0.0.1:9696/api/v1/search")
            self.assertIsNone(res)
            self.assertIn("Invalid API key (HTTP 401 Unauthorized)", engine.last_error)

    def test_timeout_diagnostics(self):
        engine = prowlarr.prowlarr()
        engine.api_key = "valid_key"
        engine.timeout = 120

        url_err = urllib.error.URLError(TimeoutError("The read operation timed out"))
        with patch('urllib.request.OpenerDirector.open', side_effect=url_err):
            res = engine.get_response("http://127.0.0.1:9696/api/v1/search")
            self.assertIsNone(res)
            self.assertIn("Request timed out after 120s", engine.last_error)

    def test_connection_refused_diagnostics(self):
        engine = prowlarr.prowlarr()
        engine.api_key = "valid_key"

        url_err = urllib.error.URLError(ConnectionRefusedError("Connection refused"))
        with patch('urllib.request.OpenerDirector.open', side_effect=url_err):
            res = engine.get_response("http://127.0.0.1:9696/api/v1/search")
            self.assertIsNone(res)
            self.assertIn("Connection refused", engine.last_error)

    def test_html_response_diagnostics(self):
        engine = prowlarr.prowlarr()
        engine.api_key = "valid_key"
        engine.get_response = MagicMock(return_value="<html><body>Cloudflare Blocked</body></html>")

        captured = []
        engine.pretty_printer_thread_safe = lambda res: captured.append(res)
        engine.search("test")

        self.assertEqual(len(captured), 1)
        self.assertIn("Received HTML instead of JSON", captured[0]['name'])

    def test_multithreaded_search(self):
        engine = prowlarr.prowlarr()
        engine.api_key = "valid_key"
        engine.multithreaded = True
        engine.thread_count = 5

        called_urls = []
        def mock_fetch(url):
            called_urls.append(url)
            if "/api/v1/indexer" in url:
                return json.dumps([
                    {"id": 10, "name": "TrackerTen", "enable": True, "protocol": "torrent"},
                    {"id": 20, "name": "TrackerTwenty", "enable": True, "protocol": "torrent"},
                    {"id": 30, "name": "UsenetNZB", "enable": True, "protocol": "usenet"},
                    {"id": 40, "name": "DisabledTracker", "enable": False, "protocol": "torrent"}
                ]), None
            elif "indexerIds=10" in url:
                return json.dumps([{
                    "guid": "g-10",
                    "title": "Release from Tracker 10",
                    "size": 1000,
                    "indexer": "TrackerTen",
                    "downloadUrl": "http://127.0.0.1:9696/dl/10"
                }]), None
            elif "indexerIds=20" in url:
                return json.dumps([{
                    "guid": "g-20",
                    "title": "Release from Tracker 20",
                    "size": 2000,
                    "indexer": "TrackerTwenty",
                    "downloadUrl": "http://127.0.0.1:9696/dl/20"
                }]), None
            return "[]", None

        engine._fetch_response = MagicMock(side_effect=mock_fetch)
        captured = []
        engine.pretty_printer_thread_safe = lambda res: captured.append(res)
        engine.search("ubuntu")

        # Releases from TrackerTen and TrackerTwenty must both be captured
        self.assertEqual(len(captured), 2)
        names = [c['name'] for c in captured]
        self.assertTrue(any("TrackerTen" in n for n in names))
        self.assertTrue(any("TrackerTwenty" in n for n in names))
        # API key must not be exposed in query string
        for url in called_urls:
            self.assertNotIn("apikey=", url)

    def test_multithreaded_zero_active_indexers_no_fallback(self):
        engine = prowlarr.prowlarr()
        engine.api_key = "valid_key"
        engine.multithreaded = True
        engine.thread_count = 5

        called_urls = []
        def mock_fetch(url):
            called_urls.append(url)
            if "/api/v1/indexer" in url:
                return json.dumps([
                    {"id": 30, "name": "UsenetOnly", "enable": True, "protocol": "usenet"},
                    {"id": 40, "name": "DisabledTracker", "enable": False, "protocol": "torrent"},
                ]), None
            return "[]", None

        engine._fetch_response = MagicMock(side_effect=mock_fetch)
        captured = []
        engine.pretty_printer_thread_safe = lambda res: captured.append(res)
        engine.search("ubuntu")

        self.assertEqual(len(captured), 0)
        self.assertEqual(len(called_urls), 1)
        self.assertIn("/api/v1/indexer", called_urls[0])

    def test_multithreaded_all_indexers_failed_reports_error(self):
        engine = prowlarr.prowlarr()
        engine.api_key = "valid_key"
        engine.multithreaded = True
        engine.thread_count = 5

        def mock_fetch(url):
            if "/api/v1/indexer" in url:
                return json.dumps([
                    {"id": 10, "name": "TrackerTen", "enable": True, "protocol": "torrent"},
                ]), None
            return None, "Request timed out after 30s"

        engine._fetch_response = MagicMock(side_effect=mock_fetch)
        captured = []
        engine.pretty_printer_thread_safe = lambda res: captured.append(res)
        engine.search("ubuntu")

        self.assertEqual(len(captured), 1)
        self.assertIn("Request timed out after 30s", captured[0]['name'])

    def test_multithreaded_disabled_fallback(self):
        engine = prowlarr.prowlarr()
        engine.api_key = "valid_key"
        engine.multithreaded = False

        called_urls = []
        def mock_get(url):
            called_urls.append(url)
            return json.dumps([{
                "guid": "g-mono",
                "title": "Monolithic Release",
                "size": 5000,
                "indexer": "MonoTracker",
                "downloadUrl": "http://127.0.0.1:9696/dl/mono"
            }])

        engine.get_response = MagicMock(side_effect=mock_get)
        captured = []
        engine.pretty_printer_thread_safe = lambda res: captured.append(res)
        engine.search("ubuntu")

        self.assertEqual(len(captured), 1)
        self.assertIn("indexerIds=-2", called_urls[0])
        self.assertNotIn("apikey=", called_urls[0])

    def test_infohash_magnet_fallback(self):
        engine = prowlarr.prowlarr()
        item = {
            "title": "Debian 12 ISO",
            "indexer": "DHTIndexer",
            "infoHash": "0123456789abcdef0123456789abcdef01234567",
            "size": 700000000,
            "protocol": "torrent",
        }
        res = engine.format_release(item)
        self.assertIsNotNone(res)
        self.assertTrue(res['link'].startswith("magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"))

    def test_safe_int_config_guard(self):
        self.assertEqual(prowlarr._safe_int("25", 10), 25)
        self.assertEqual(prowlarr._safe_int("invalid", 10), 10)
        self.assertEqual(prowlarr._safe_int(None, 30), 30)
        self.assertEqual(prowlarr._safe_int(True, 10), 10)
        self.assertEqual(prowlarr._safe_int(0, 10, min_val=1), 1)

    def test_download_torrent_single_request_and_no_api_key_leak(self):
        import io
        engine = prowlarr.prowlarr()
        engine.url = "http://127.0.0.1:9696"
        engine.api_key = "secret_prowlarr_key"

        captured_headers = {}

        class DummyResp:
            headers = {}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return b"d8:announce19:http://example.com/e"

        def fake_open(req, timeout=None):
            captured_headers.update(dict(req.header_items()))
            return DummyResp()

        stdout_buf = io.StringIO()
        with patch('urllib.request.OpenerDirector.open', side_effect=fake_open), \
             patch('sys.stdout', stdout_buf):
            engine.download_torrent("https://external-tracker.example/file.torrent")

        # X-Api-Key must NOT be sent to external tracker URLs
        self.assertNotIn('X-api-key', captured_headers)
        self.assertNotIn('X-Api-Key', captured_headers)

        output = stdout_buf.getvalue().strip()
        tmp_path, orig_url = output.split(' ', 1)
        self.assertEqual(orig_url, "https://external-tracker.example/file.torrent")
        self.assertTrue(os.path.exists(tmp_path))
        try:
            with open(tmp_path, 'rb') as f:
                self.assertEqual(f.read(), b"d8:announce19:http://example.com/e")
        finally:
            os.unlink(tmp_path)

    def test_download_torrent_magnet_redirect(self):
        import io
        engine = prowlarr.prowlarr()
        engine.url = "http://127.0.0.1:9696"
        engine.api_key = "secret_prowlarr_key"

        magnet = "magnet:?xt=urn:btih:abcdef123456"
        http_err = urllib.error.HTTPError(
            "http://127.0.0.1:9696/1/download",
            302,
            "Found",
            {"Location": magnet},
            io.BytesIO(b""),
        )
        stdout_buf = io.StringIO()
        with patch('urllib.request.OpenerDirector.open', side_effect=http_err), \
             patch('sys.stdout', stdout_buf):
            engine.download_torrent("http://127.0.0.1:9696/1/download")

        self.assertEqual(stdout_buf.getvalue().strip(), f"{magnet} http://127.0.0.1:9696/1/download")

    def test_download_torrent_rejects_html_payload(self):
        engine = prowlarr.prowlarr()
        engine.url = "http://127.0.0.1:9696"
        engine.api_key = "secret_prowlarr_key"

        class HtmlResp:
            headers = {'Content-Type': 'text/html'}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return b"<html><body>Login Required</body></html>"

        with patch('urllib.request.OpenerDirector.open', return_value=HtmlResp()):
            res, err = engine._download_to_temp_or_magnet("http://127.0.0.1:9696/1/download", send_api_key=True)
            self.assertIsNone(res)
            self.assertIn("non-torrent response", err)

        mock_helpers = MagicMock()
        with patch('urllib.request.OpenerDirector.open', return_value=HtmlResp()), \
             patch.object(prowlarr, 'helpers', mock_helpers):
            with self.assertRaises(SystemExit) as ctx:
                engine.download_torrent("http://127.0.0.1:9696/1/download")
            self.assertIn("non-torrent response", str(ctx.exception))
            mock_helpers.download_file.assert_not_called()

    def test_download_torrent_prowlarr_http_error_no_retry_and_xml_detail(self):
        import io
        engine = prowlarr.prowlarr()
        engine.url = "http://127.0.0.1:9696"
        engine.api_key = "secret_prowlarr_key"

        xml_500 = b'<?xml version="1.0" encoding="UTF-8"?><error code="500" description="Download failed: Site responded with html content." />'
        http_500 = urllib.error.HTTPError(
            "http://127.0.0.1:9696/108/download",
            500,
            "Internal Server Error",
            {},
            io.BytesIO(xml_500),
        )
        mock_helpers = MagicMock()
        with patch('urllib.request.OpenerDirector.open', side_effect=http_500), \
             patch.object(prowlarr, 'helpers', mock_helpers):
            with self.assertRaises(SystemExit) as ctx:
                engine.download_torrent("http://127.0.0.1:9696/108/download?link=abc")
            msg = str(ctx.exception)
            self.assertIn("HTTP 500", msg)
            self.assertIn("Site responded with html content", msg)
            mock_helpers.download_file.assert_not_called()

        xml_429 = b'<?xml version="1.0" encoding="UTF-8"?><error code="429" description="Indexer is disabled till 00:14:51 due to recent failures." />'
        http_429 = urllib.error.HTTPError(
            "http://127.0.0.1:9696/108/download",
            429,
            "Too Many Requests",
            {"Retry-After": "300"},
            io.BytesIO(xml_429),
        )
        with patch('urllib.request.OpenerDirector.open', side_effect=http_429), \
             patch.object(prowlarr, 'helpers', mock_helpers):
            with self.assertRaises(SystemExit) as ctx:
                engine.download_torrent("http://127.0.0.1:9696/108/download?link=abc")
            msg = str(ctx.exception)
            self.assertIn("HTTP 429", msg)
            self.assertIn("Indexer is disabled", msg)
            self.assertIn("Retry-After: 300s", msg)
            mock_helpers.download_file.assert_not_called()

    def test_safe_redirect_handler_strips_api_key_cross_host(self):
        import io
        import urllib.request
        handler = prowlarr._SafeRedirectHandler("http://127.0.0.1:9696")

        req = urllib.request.Request("http://127.0.0.1:9696/1/download")
        req.add_header("X-Api-Key", "secret_key")

        cross_req = handler.redirect_request(
            req, io.BytesIO(b""), 302, "Found", {}, "https://external-tracker.example/dl.torrent"
        )
        self.assertIsNotNone(cross_req)
        self.assertFalse(cross_req.has_header("X-Api-Key"))

        same_req = handler.redirect_request(
            req, io.BytesIO(b""), 302, "Found", {}, "http://127.0.0.1:9696/2/download"
        )
        self.assertIsNotNone(same_req)
        self.assertEqual(same_req.get_header("X-api-key"), "secret_key")

    def test_fetch_response_gzip_decompression(self):
        import gzip
        engine = prowlarr.prowlarr()
        engine.url = "http://127.0.0.1:9696"
        engine.api_key = "valid_key"

        payload = json.dumps([{"title": "Gzipped Release"}]).encode('utf-8')
        compressed = gzip.compress(payload)

        class GzipResp:
            headers = {'Content-Encoding': 'gzip'}
            def __init__(self):
                self.headers = GzipResp.DummyHeaders()
            class DummyHeaders:
                def get(self, k, d=''):
                    return 'gzip' if k.lower() == 'content-encoding' else d
                def get_content_charset(self):
                    return 'utf-8'
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return compressed

        with patch('urllib.request.OpenerDirector.open', return_value=GzipResp()):
            text, err = engine._fetch_response("http://127.0.0.1:9696/api/v1/search?query=test")
        self.assertIsNone(err)
        self.assertIn("Gzipped Release", text)

    def test_is_prowlarr_url_with_url_base(self):
        engine = prowlarr.prowlarr()
        engine.url = "https://nas.local:9696/prowlarr"
        self.assertTrue(engine._is_prowlarr_url("https://nas.local:9696/prowlarr/api/v1/search"))
        self.assertFalse(engine._is_prowlarr_url("https://nas.local:9696/prowlarr-evil/dl"))
        self.assertFalse(engine._is_prowlarr_url("https://evil.example/prowlarr/api/v1/search"))

    def test_get_indexers_filters_capabilities_supports_search_exclude_and_priority(self):
        engine = prowlarr.prowlarr()
        engine.api_key = "valid_key"
        engine.exclude_indexers = ["SlowTracker", "50"]

        mock_indexers = [
            {
                "id": 10, "name": "LowPriorityMovies", "enable": True, "protocol": "torrent",
                "supportsSearch": True, "priority": 40,
                "capabilities": {"categories": [{"id": 2000, "subCategories": [{"id": 2040}]}]}
            },
            {
                "id": 20, "name": "HighPriorityMoviesHD", "enable": True, "protocol": "torrent",
                "supportsSearch": True, "priority": 5,
                "capabilities": {"categories": [{"id": 2040}]}
            },
            {
                "id": 30, "name": "BooksOnly", "enable": True, "protocol": "torrent",
                "supportsSearch": True, "priority": 1,
                "capabilities": {"categories": [{"id": 7000, "subCategories": [{"id": 7020}]}]}
            },
            {
                "id": 40, "name": "RssOnly", "enable": True, "protocol": "torrent",
                "supportsSearch": False, "priority": 1,
                "capabilities": {"categories": [{"id": 2000}]}
            },
            {
                "id": 45, "name": "SlowTracker", "enable": True, "protocol": "torrent",
                "supportsSearch": True, "priority": 1,
                "capabilities": {"categories": [{"id": 2000}]}
            },
            {
                "id": 50, "name": "ExcludedById", "enable": True, "protocol": "torrent",
                "supportsSearch": True, "priority": 1,
                "capabilities": {"categories": [{"id": 2000}]}
            },
        ]
        engine.get_response = MagicMock(return_value=json.dumps(mock_indexers))
        filtered = engine.get_indexers("inception", categories=["2000"])
        self.assertIsNotNone(filtered)
        self.assertEqual([i["id"] for i in filtered], [20, 10])

    def test_freeleech_only_filter(self):
        engine = prowlarr.prowlarr()
        engine.freeleech_only = True
        engine.show_flags = False

        fl_item = {
            "title": "Freeleech Release",
            "indexer": "PrivateTracker",
            "indexerFlags": ["G_Freeleech"],
            "downloadUrl": "http://127.0.0.1:9696/dl/1",
            "protocol": "torrent",
            "size": 1000,
        }
        half_item = {
            "title": "Halfleech Release",
            "indexer": "PrivateTracker",
            "indexerFlags": ["G_Halfleech"],
            "downloadUrl": "http://127.0.0.1:9696/dl/2",
            "protocol": "torrent",
            "size": 1000,
        }
        plain_item = {
            "title": "Regular Release",
            "indexer": "PrivateTracker",
            "downloadUrl": "http://127.0.0.1:9696/dl/3",
            "protocol": "torrent",
            "size": 1000,
        }

        self.assertIsNotNone(engine.format_release(fl_item))
        self.assertIsNone(engine.format_release(half_item))
        self.assertIsNone(engine.format_release(plain_item))

    def test_verify_ssl_false_configures_unverified_https_handler(self):
        import ssl
        import urllib.request
        engine = prowlarr.prowlarr()
        engine.verify_ssl = False
        opener = engine._build_opener()
        https_handlers = [h for h in opener.handlers if isinstance(h, urllib.request.HTTPSHandler)]
        self.assertEqual(len(https_handlers), 1)
        self.assertEqual(https_handlers[0]._context.verify_mode, ssl.CERT_NONE)


if __name__ == '__main__':
    unittest.main()
