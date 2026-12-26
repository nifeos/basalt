"""Tests of how `helpers/packages.py fetch` and `helpers/recipe_bump.py get` download a source: a
brief server failure is tried again, with the waits recorded here so no test waits.

    python3 -m unittest discover -s helpers/tests

Name provisional.
"""

import contextlib
import hashlib
import http.server
import io
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

HELPERS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HELPERS))

import packages  # found through the line above
import recipe_bump  # found through the line above


def reply(status, body=b""):
    """A handler action that answers `status` with `body`."""
    def action(handler):
        handler.send_response(status)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    return action


def cut_body(body, content_length):
    """A handler action that promises `content_length` bytes and sends only `body`."""
    def action(handler):
        handler.send_response(200)
        handler.send_header("Content-Length", str(content_length))
        handler.end_headers()
        handler.wfile.write(body)
        handler.wfile.flush()
        handler.close_connection = True

    return action


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests += 1
        action = self.server.replies.pop(0) if self.server.replies else self.server.default
        action(self)

    def log_message(self, format, *args):
        pass


class StandIn(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.requests = 0
        self.replies = []
        self.default = reply(503)


class StandInCase(unittest.TestCase):
    """A stand-in HTTP server on a free local port, with `packages.time.sleep` recording waits."""

    def setUp(self):
        self.server = StandIn()
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self.thread.start()
        self.sleeps = []
        sleep = mock.patch.object(packages.time, "sleep", side_effect=self.sleeps.append)
        sleep.start()
        self.addCleanup(sleep.stop)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def url(self, path="/source.tar.gz"):
        return f"http://127.0.0.1:{self.server.server_address[1]}{path}"


class FetchRetries(StandInCase):
    def test_a_503_followed_by_200_succeeds_and_says_so_on_stderr(self):
        body = b"the source archive"
        want = hashlib.sha256(body).hexdigest()
        self.server.replies = [reply(503), reply(200, body)]
        url = self.url()
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "source.tar.gz"
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                packages.fetch(url, path, want)
            self.assertEqual(path.read_bytes(), body)
        self.assertEqual(self.server.requests, 2)
        self.assertEqual(self.sleeps, [2])
        self.assertIn(f"packages: {url}: try 1 of 8 failed", err.getvalue())
        self.assertIn("trying again in 2 seconds", err.getvalue())
        self.assertNotIn("try 1 of 8", out.getvalue())
        self.assertNotIn("trying again", out.getvalue())

    def test_a_lasting_503_gives_up_after_eight_attempts(self):
        self.server.default = reply(503)
        url = self.url()
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "source.tar.gz"
            err = io.StringIO()
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err),
                self.assertRaises(SystemExit),
            ):
                packages.fetch(url, path, "0" * 64)
            self.assertFalse(path.exists())
        self.assertEqual(self.server.requests, 8)
        self.assertEqual(self.sleeps, [2, 4, 8, 16, 32, 64, 128])
        self.assertIn(url, err.getvalue())
        self.assertIn("gave up after 8 attempts", err.getvalue())

    def test_a_404_is_not_retried(self):
        self.server.default = reply(404)
        url = self.url()
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "source.tar.gz"
            err = io.StringIO()
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err),
                self.assertRaises(SystemExit),
            ):
                packages.fetch(url, path, "0" * 64)
            self.assertFalse(path.exists())
        self.assertEqual(self.server.requests, 1)
        self.assertEqual(self.sleeps, [])
        self.assertIn("HTTP 404", err.getvalue())
        self.assertIn("not retried", err.getvalue())

    def test_a_429_followed_by_200_succeeds_on_the_next_try(self):
        body = b"served after the rate limit"
        self.server.replies = [reply(429), reply(200, body)]
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "source.tar.gz"
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                packages.fetch(self.url(), path, hashlib.sha256(body).hexdigest())
            self.assertEqual(path.read_bytes(), body)
        self.assertEqual(self.server.requests, 2)
        self.assertEqual(self.sleeps, [2])

    def test_a_wrong_checksum_fails_once_and_leaves_no_file(self):
        self.server.replies = [reply(200, b"some other bytes")]
        want = hashlib.sha256(b"what the recipe names").hexdigest()
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "source.tar.gz"
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                packages.fetch(self.url(), path, want)
            self.assertFalse(path.exists())
        self.assertEqual(self.server.requests, 1)
        self.assertEqual(self.sleeps, [])

    def flaky(self, first_error):
        """A patched `urlopen` that raises `first_error` once, then opens the real server."""
        real_urlopen = urllib.request.urlopen
        calls = []

        def urlopen(request, timeout=None):
            calls.append(1)
            if len(calls) == 1:
                raise first_error
            return real_urlopen(request, timeout=timeout)

        return urlopen, calls

    def test_a_timeout_is_retried(self):
        body = b"served after a timeout"
        self.server.replies = [reply(200, body)]
        urlopen, calls = self.flaky(TimeoutError("timed out"))
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "source.tar.gz"
            with (
                mock.patch.object(packages.urllib.request, "urlopen", urlopen),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                packages.fetch(self.url(), path, hashlib.sha256(body).hexdigest())
            self.assertEqual(path.read_bytes(), body)
        self.assertEqual(calls, [1, 1])
        self.assertEqual(self.sleeps, [2])

    def test_a_connection_error_is_retried(self):
        body = b"served after a refused connection"
        self.server.replies = [reply(200, body)]
        error = urllib.error.URLError(ConnectionRefusedError("connection refused"))
        urlopen, calls = self.flaky(error)
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "source.tar.gz"
            with (
                mock.patch.object(packages.urllib.request, "urlopen", urlopen),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                packages.fetch(self.url(), path, hashlib.sha256(body).hexdigest())
            self.assertEqual(path.read_bytes(), body)
        self.assertEqual(calls, [1, 1])
        self.assertEqual(self.sleeps, [2])

    def test_a_body_that_ends_early_is_retried(self):
        body = b"the whole body"
        self.server.replies = [cut_body(b"the whole", len(body)), reply(200, body)]
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "source.tar.gz"
            err = io.StringIO()
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err),
            ):
                packages.fetch(self.url(), path, hashlib.sha256(body).hexdigest())
            self.assertEqual(path.read_bytes(), body)
        self.assertEqual(self.server.requests, 2)
        self.assertEqual(self.sleeps, [2])
        self.assertIn("the body ended early", err.getvalue())


class RecipeBumpGet(StandInCase):
    def test_a_503_followed_by_200_succeeds_with_the_recipe_bump_prefix(self):
        body = b"the index entry"
        self.server.replies = [reply(503), reply(200, body)]
        url = self.url("/index")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            data = recipe_bump.get(url)
        self.assertEqual(data, body)
        self.assertEqual(self.server.requests, 2)
        self.assertEqual(self.sleeps, [2])
        self.assertIn(f"recipe_bump: {url}: try 1 of 5 failed", err.getvalue())
        self.assertIn("trying again in 2 seconds", err.getvalue())

    def test_a_lasting_503_raises_http_error_after_five_attempts(self):
        self.server.default = reply(503)
        url = self.url("/index")
        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(urllib.error.HTTPError) as caught,
        ):
            recipe_bump.get(url)
        self.assertIsInstance(caught.exception, OSError)
        self.assertEqual(self.server.requests, 5)
        self.assertEqual(self.sleeps, [2, 4, 8, 16])


class LocalSources(unittest.TestCase):
    def test_a_vendored_path_fetches_with_no_network_attempt(self):
        body = b"vendored source archive"
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / "recipes" / "sources").mkdir(parents=True)
            (root / "recipes" / "sources" / "pkg-1.0-source.tar.gz").write_bytes(body)
            dest = root / "fetched.tar.gz"
            with (
                mock.patch.object(packages, "BASALT", root),
                mock.patch.object(
                    packages.urllib.request, "urlopen", side_effect=AssertionError("network")
                ) as urlopen,
                mock.patch.object(packages, "download", side_effect=AssertionError("network")),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                packages.fetch(
                    "recipes/sources/pkg-1.0-source.tar.gz",
                    dest,
                    hashlib.sha256(body).hexdigest(),
                )
            urlopen.assert_not_called()
            self.assertEqual(dest.read_bytes(), body)

    def test_a_file_url_fetches_with_no_network_attempt(self):
        body = b"a local file"
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            source = root / "source.bin"
            source.write_bytes(body)
            dest = root / "fetched.bin"
            with (
                mock.patch.object(
                    packages.urllib.request, "urlopen", side_effect=AssertionError("network")
                ) as urlopen,
                mock.patch.object(packages, "download", side_effect=AssertionError("network")),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                packages.fetch(
                    source.as_uri(), dest, hashlib.sha256(body).hexdigest()
                )
            urlopen.assert_not_called()
            self.assertEqual(dest.read_bytes(), body)


if __name__ == "__main__":
    unittest.main()
