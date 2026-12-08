"""Saved board discovery and one-time Chrome launch tickets."""
import hashlib
import hmac
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
from threading import Thread
from urllib.parse import urlsplit

from career import discover
import re

STARTER_BOARDS = [
    ["greenhouse", "razorpaysoftwareprivatelimited", "Razorpay"],
    ["lever", "meesho", "Meesho"],
    ["greenhouse", "rubrik", "Rubrik"],
    ["smartrecruiters", "BoschGroup", "Bosch"],
    ["smartrecruiters", "Nagarro1", "Nagarro"],
    ["smartrecruiters", "WesternDigital", "Western Digital"],
]
APPLY_HOSTS = {"job-boards.greenhouse.io", "boards.greenhouse.io",
               "jobs.lever.co", "jobs.eu.lever.co", "jobs.ashbyhq.com"}


def parse_board(value, employer):
    url = urlsplit(value.strip())
    domains = {
        "boards.greenhouse.io": "greenhouse", "job-boards.greenhouse.io": "greenhouse",
        "jobs.lever.co": "lever", "jobs.ashbyhq.com": "ashby",
        "careers.smartrecruiters.com": "smartrecruiters", "jobs.smartrecruiters.com": "smartrecruiters",
    }
    if url.scheme != "https" or url.netloc not in domains:
        raise ValueError("Paste a supported Greenhouse, Lever, Ashby or SmartRecruiters career-page link.")
    slug = url.path.strip("/").split("/")[0]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", slug):
        raise ValueError("The career-page link needs an employer name in its path.")
    return [domains[url.netloc], slug, employer.strip() or slug]

def scan(boards, lookup=discover):
    jobs, failures = [], []
    for provider, slug, employer in boards:
        try:
            jobs.extend(lookup(provider, slug, employer))
        except (OSError, ValueError, TypeError, KeyError):
            failures.append(employer)
    return jobs, failures


def application_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in APPLY_HOSTS:
        raise ValueError("One-click fill supports Greenhouse, Lever and Ashby job links.")
    parts = parsed.path.strip("/").split("/")
    if parsed.hostname.startswith("jobs.lever") and len(parts) == 2:
        path = parsed.path.rstrip("/") + "/apply"
        return parsed._replace(path=path, fragment="").geturl()
    if parsed.hostname == "jobs.ashbyhq.com" and len(parts) == 2:
        path = parsed.path.rstrip("/") + "/application"
        return parsed._replace(path=path, fragment="").geturl()
    if len(parts) >= 3 and len(parts) <= 4:
        return url
    raise ValueError("Select a specific employer job link.")


def open_ticket(url, secret):
    token = secrets.token_hex(24)
    target = application_url(url)
    message = f"{token}\n{target}".encode()
    signature = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    data = ("<!doctype html><title>Opening application</title><pre hidden>" + html.escape(json.dumps({"token": token, "url": target, "signature": signature})) + "</pre><p>Opening application with AutoCareer AI. Keep this tab open for a moment.</p>").encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != f"/autocareer-launch/{token}" or self.server.used:
                self.send_error(404)
                return
            self.server.used = True
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.used = False
    def serve():
        from threading import Timer
        timer = Timer(45, server.shutdown)
        timer.daemon = True
        timer.start()
        try:
            server.serve_forever()
        finally:
            timer.cancel()
            server.server_close()
    Thread(target=serve, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/autocareer-launch/{token}"
