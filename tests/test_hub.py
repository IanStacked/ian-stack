"""Runs the hub in front of small stand-ins for the three pages. python3 -m unittest discover tests"""

import http.client
import json
import socket
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "add-ons/hub"))
import hub  # noqa: E402

HTML = "text/html; charset=utf-8"
# Shaped like the real ones: the Factory and Context leave out <body>, Data has it.
FACTORY = '<!doctype html><html lang="en"><meta charset="utf-8"><title>T</title>\n<style>a { color: red; }</style><h1>Tråce</h1></html>'
DATA = '<!doctype html>\n<html lang="en"><head><style>a{}</style></head><body class="wide">\n<header>Data</header></body></html>'
CONTEXT = '<!doctype html>\n<html lang="en"><style>a {}</style>\n<h1>Context layer</h1></html>'


class Stub(BaseHTTPRequestHandler):
    """Answers from the server's `pages`, and remembers what it was asked."""

    def answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.asked.append((self.command, self.path, dict(self.headers), body))
        status, headers, content = self.server.pages.get(self.path, (404, {"Content-Type": HTML}, "Not found"))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content.encode())

    do_GET = do_POST = answer

    def log_message(self, *args):
        pass


class HubTest(unittest.TestCase):
    def serve(self, server):
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def stub(self, pages):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        server.pages, server.asked = pages, []
        server.url = f"http://127.0.0.1:{server.server_port}"
        return self.serve(server)

    def setUp(self):
        page = lambda content: (200, {"Content-Type": HTML, "Cache-Control": "max-age=60"}, content)
        self.factory = self.stub({"/": page(FACTORY), "/task/abc": page(FACTORY), "/settings?saved": page(FACTORY)})
        self.data = self.stub({"/": page(DATA)})
        self.context = self.stub({"/": page(CONTEXT), "/?project=a&q=b%20c": page(CONTEXT)})
        self.hub = self.serve(
            hub.server(0, factory=self.factory.url, data=self.data.url, context=self.context.url + "/")
        )
        self.host = f"127.0.0.1:{self.hub.server_port}"

    def ask(self, path, method="GET", body=None, headers={}):
        connection = http.client.HTTPConnection(self.host, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path, body, headers)
        answer = connection.getresponse()
        answer.content = answer.read()
        return answer

    def check_bar(self, content, active):
        text = content.decode()
        self.assertEqual(text.count('<nav id="ian-stack"'), 1)
        for tab, name in {"factory": "Factory", "data": "Data", "context": "Context"}.items():
            current = " aria-current=page" if tab == active else ""
            self.assertIn(f'<a href="/{tab}/"{current}>{name}</a>', text)

    def test_only_this_computer_can_reach_it(self):
        self.assertEqual(self.hub.server_address[0], "127.0.0.1")

    def test_redirects_to_a_tab(self):
        for path, to in {
            "/": "/factory/",
            "/factory": "/factory/",
            "/data": "/data/",
            "/context": "/context/",
            "/context?q=a%20b&project=c": "/context/?q=a%20b&project=c",
        }.items():
            with self.subTest(path):
                answer = self.ask(path)
                self.assertEqual((answer.status, answer.getheader("Location")), (302, to))

    def test_every_tab_shows_its_page_with_the_bar(self):
        for tab, page, before in (
            ("factory", FACTORY, "</style>"),
            ("data", DATA, '<body class="wide">'),
            ("context", CONTEXT, "</style>"),
        ):
            with self.subTest(tab):
                answer = self.ask(f"/{tab}/")
                self.assertEqual((answer.status, answer.getheader("Content-Type")), (200, HTML))
                self.assertEqual(answer.headers.get_all("Cache-Control"), ["no-store"])
                self.assertEqual(int(answer.getheader("Content-Length")), len(answer.content))
                self.check_bar(answer.content, tab)
                start, end = page.split(before)
                self.assertTrue(answer.content.startswith(f"{start}{before}<style>".encode()))
                self.assertTrue(answer.content.endswith(f"</nav>{end}".encode()))

    def test_pages_with_little_or_no_structure_get_the_bar_too(self):
        self.assertTrue(hub.with_bar(b"<HEAD><title>x</title>", "data").startswith(b"<HEAD><style>"))
        self.assertTrue(hub.with_bar(b"<header>x</header>", "data").endswith(b"</nav><header>x</header>"))

    def test_paths_and_searches_reach_the_page_without_the_tab(self):
        self.assertEqual(self.ask("/factory/task/abc").status, 200)
        self.assertEqual(self.ask("/factory/settings?saved").status, 200)
        self.assertEqual(self.ask("/context/?project=a&q=b%20c").status, 200)
        self.assertEqual([path for _, path, _, _ in self.factory.asked], ["/task/abc", "/settings?saved"])
        self.assertEqual(self.context.asked[0][1], "/?project=a&q=b%20c")

    def test_a_page_the_tool_does_not_have_stays_a_404(self):
        answer = self.ask("/data/nothing")
        self.assertEqual(answer.status, 404)
        self.check_bar(answer.content, "data")

    def test_saving_settings(self):
        headers = {"Origin": f"http://{self.host}", "Content-Type": "application/x-www-form-urlencoded"}
        for location, expected in {
            "/settings?saved": "/factory/settings?saved",
            "settings?saved": "settings?saved",
            "https://example.com/": "https://example.com/",
            "//example.com/": "//example.com/",
        }.items():
            with self.subTest(location):
                self.factory.pages["/settings"] = (303, {"Location": location}, "")
                answer = self.ask("/factory/settings", "POST", b"builder=a%3Ab&reviewer=", headers)
                self.assertEqual((answer.status, answer.getheader("Location")), (303, expected))
                method, path, got, body = self.factory.asked[-1]
                self.assertEqual((method, path, body), ("POST", "/settings", b"builder=a%3Ab&reviewer="))
                self.assertEqual(got["Host"], self.host)
                self.assertEqual(got["Origin"], headers["Origin"])
                self.assertEqual(got["Content-Type"], headers["Content-Type"])

    def test_posting_through_the_private_name(self):
        self.factory.pages["/settings"] = (303, {"Location": "settings?saved"}, "")
        headers = {"Host": "stack.example", "Origin": "https://stack.example"}
        self.assertEqual(self.ask("/factory/settings", "POST", b"builder=", headers).status, 303)
        self.assertEqual(self.factory.asked[0][2]["Host"], "stack.example")

    def test_posting_without_an_origin(self):
        self.factory.pages["/settings"] = (303, {"Location": "settings?saved"}, "")
        self.assertEqual(self.ask("/factory/settings", "POST", b"builder=").status, 303)

    def test_another_site_cannot_post(self):
        for origin in ("https://evil.example", f"http://{self.host}.evil.example", "null", ""):
            with self.subTest(origin):
                self.assertEqual(self.ask("/factory/settings", "POST", b"builder=", {"Origin": origin}).status, 403)
        self.assertEqual(self.factory.asked, [])

    def test_only_the_factory_takes_posts(self):
        for path in ("/data/", "/context/", "/factory", "/", "/other"):
            with self.subTest(path):
                self.assertEqual(self.ask(path, "POST", b"x").status, 404)

    def test_the_data_tabs_task_links_open_in_the_factory_tab(self):
        links = ["http://127.0.0.1:3790/task/a1", f"{self.factory.url}/task/b2", "https://github.com/x/y/pull/1"]
        self.data.pages["/data.json"] = (200, {"Content-Type": "application/json"}, json.dumps(links))
        answer = self.ask("/data/data.json")
        self.assertEqual(
            json.loads(answer.content), ["/factory/task/a1", "/factory/task/b2", "https://github.com/x/y/pull/1"]
        )
        self.assertEqual(int(answer.getheader("Content-Length")), len(answer.content))
        self.assertEqual(answer.getheader("Content-Type"), "application/json")
        self.assertEqual(answer.getheader("Cache-Control"), "no-store")

    def test_a_stopped_page_says_so_and_keeps_the_bar(self):
        with socket.socket() as taken:  # bound but not listening, so nothing answers there
            taken.bind(("127.0.0.1", 0))
            for tab, name in {"factory": "Factory", "data": "Data", "context": "Context"}.items():
                with self.subTest(tab):
                    self.hub.upstreams[tab] = f"http://127.0.0.1:{taken.getsockname()[1]}"
                    answer = self.ask(f"/{tab}/")
                    self.assertEqual((answer.status, answer.getheader("Content-Type")), (502, HTML))
                    self.assertIn(f"{name} is stopped", answer.content.decode())
                    self.check_bar(answer.content, tab)

    def test_unknown_paths(self):
        for path in ("/nothing", "/settings", "/factoryx/", "/task/abc"):
            with self.subTest(path):
                self.assertEqual(self.ask(path).status, 404)


if __name__ == "__main__":
    unittest.main()
