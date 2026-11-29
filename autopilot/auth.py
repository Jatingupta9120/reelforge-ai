"""One-time OAuth for YouTube (loopback flow, no extra libraries).
Stores the refresh token in .secrets/tokens/youtube.json (git-ignored)."""
from __future__ import annotations

import secrets as pysecrets
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

from .env import Secrets, TokenStore
from .httpclient import HttpClient

SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube"


def youtube(port: int = 8765) -> None:
    sec = Secrets()
    cid, csecret = sec.get("YOUTUBE_CLIENT_ID"), sec.get("YOUTUBE_CLIENT_SECRET")
    if not cid or not csecret:
        raise SystemExit("Put YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET in .env first (see README).")
    redirect = f"http://127.0.0.1:{port}/"
    state = pysecrets.token_urlsafe(16)
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": SCOPES,
        "access_type": "offline", "prompt": "consent", "state": state})
    box: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = parse_qs(urlparse(self.path).query)
            box.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h2>creator-autopilot: done, you can close this tab.</h2>".encode())

        def log_message(self, *a):
            pass

    print("Opening the Google consent page. If it does not open, paste this URL into your browser:\n" + url)
    webbrowser.open(url)
    HTTPServer(("127.0.0.1", port), Handler).handle_request()
    if box.get("state") != state or "code" not in box:
        raise SystemExit(f"Authorization failed: {box.get('error', 'state mismatch')}")
    tok = HttpClient().post("https://oauth2.googleapis.com/token", data={
        "code": box["code"], "client_id": cid, "client_secret": csecret,
        "redirect_uri": redirect, "grant_type": "authorization_code"}).json()
    if "refresh_token" not in tok:
        raise SystemExit("Google returned no refresh token; remove the app's access in your Google account and retry.")
    TokenStore().save("youtube", {"refresh_token": tok["refresh_token"]})
    print("Saved YouTube refresh token to .secrets/tokens/youtube.json")


PROVIDERS = {"youtube": youtube}
