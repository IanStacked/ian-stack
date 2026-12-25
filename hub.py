#!/usr/bin/env python3
"""One private website with a tab for each part of Ian Stack that has a page. Each page still works on its own.

It only answers this computer. The private-names proxy is what lets Ian's other devices in.
"""

import argparse
import http.client
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

FACTORY = "http://127.0.0.1:3790"  # also what the data page's links to the Factory start with
TABS = {"factory": "Factory", "data": "Data", "context": "Context"}
FORWARDED = ("Host", "Origin", "Content-Type")
TIMEOUT = 60  # seconds a page may take
# The bar sits in room made above <body>, so it is full width whatever a page does with its body.
STYLE = """<style>
html { padding-top: 49px; }
#ian-stack { position: absolute; top: 0; left: 0; right: 0; height: 48px; display: flex; justify-content: center;
  border-bottom: 1px solid #8884; font: 15px/48px system-ui, sans-serif; }
#ian-stack a { padding: 0 20px; color: inherit; text-decoration: none; opacity: .7; }
#ian-stack a[aria-current] { font-weight: 600; opacity: 1; box-shadow: inset 0 -3px #c60; }
</style>"""
STOPPED = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{name} is stopped</title>
<style>:root {{ color-scheme: light dark; }}
body {{ font: 16px/1.5 system-ui, sans-serif; max-width: 760px; margin: 0 auto; padding: 20px 16px; }}</style></head>
<body><h1>{name} is stopped</h1><p>Its page is not answering right now. The other tabs still work.</p></body></html>"""


def with_bar(html, active):
    """The page with the tabs at the top. Pages may leave out <body>, and then it starts after their styles."""
    links = "".join(
        f'<a href="/{tab}/"{" aria-current=page" if tab == active else ""}>{name}</a>' for tab, name in TABS.items()
    )
    bar = f'{STYLE}<nav id="ian-stack" aria-label="Ian Stack">{links}</nav>'.encode()
    for start in (rb"<body\b[^>]*>", rb"</style\s*>", rb"<head\b[^>]*>"):
        if found := re.search(start, html, re.IGNORECASE):
            return html[: found.end()] + bar + html[found.end() :]
    return bar + html


class Hub(BaseHTTPRequestHandler):
    def do_GET(self):
        path, mark, query = self.path.partition("?")
        tab, slash, rest = path.removeprefix("/").partition("/")
        if path == "/":
            self.reply(302, location="/factory/")
        elif tab not in TABS:
            self.reply(404, b"Not found")
        elif not slash:
            self.reply(302, location=f"/{tab}/{mark}{query}")
        else:
            self.proxy(tab, f"/{rest}{mark}{query}")

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        origin = self.headers.get("Origin")
        # A browser says which site a form was on. Another site's form could otherwise post here.
        if origin is not None and urlsplit(origin).netloc != self.headers.get("Host"):
            self.reply(403, b"This came from another site.")
        elif self.path.startswith("/factory/"):
            self.proxy("factory", self.path.removeprefix("/factory"), body)
        else:
            self.reply(404, b"Not found")

    def proxy(self, tab, path, body=None):
        headers = {name: self.headers[name] for name in FORWARDED if name in self.headers}
        upstream = http.client.HTTPConnection(urlsplit(self.server.upstreams[tab]).netloc, timeout=TIMEOUT)
        try:
            upstream.request(self.command, path, body, headers)
            answer = upstream.getresponse()
            content = answer.read()
        except (OSError, http.client.HTTPException):
            page = STOPPED.format(name=TABS[tab]).encode()
            return self.reply(502, with_bar(page, tab), "text/html; charset=utf-8")
        finally:
            upstream.close()

        kind = answer.getheader("Content-Type", "")
        if kind.lower().startswith("text/html"):
            content = with_bar(content, tab)
        elif tab == "data" and path.partition("?")[0] == "/data.json":
            for factory in {FACTORY, self.server.upstreams["factory"]}:
                content = content.replace(f"{factory}/task/".encode(), b"/factory/task/")
        location = answer.getheader("Location", "")
        if location.startswith("/") and not location.startswith("//"):
            location = f"/{tab}{location}"
        self.reply(answer.status, content, kind, location)

    def reply(self, status, content=b"", kind="text/plain; charset=utf-8", location=""):
        self.send_response(status)
        if kind:
            self.send_header("Content-Type", kind)
        if location:
            self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *args):
        pass  # it would write down every search of the chats


def server(port, **upstreams):
    hub = ThreadingHTTPServer(("127.0.0.1", port), Hub)
    hub.upstreams = {tab: url.rstrip("/") for tab, url in upstreams.items()}
    return hub


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    env = os.environ.get
    parser.add_argument("--port", type=int, default=env("IAN_STACK_HUB_PORT", "3793"))
    parser.add_argument("--factory", metavar="URL", default=env("IAN_STACK_FACTORY_URL", FACTORY))
    parser.add_argument("--data", metavar="URL", default=env("IAN_STACK_DATA_URL", "http://127.0.0.1:3791"))
    parser.add_argument("--context", metavar="URL", default=env("IAN_STACK_CONTEXT_URL", "http://127.0.0.1:3792"))
    args = parser.parse_args()
    hub = server(args.port, factory=args.factory, data=args.data, context=args.context)
    print(f"http://127.0.0.1:{hub.server_port}", flush=True)
    hub.serve_forever()


if __name__ == "__main__":
    main()
