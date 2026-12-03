"""A small HTTP client for the pen-test scripts: cookies, CSRF, SNI to the lab proxy.

Stdlib only. Every connection goes through rail.check(), so a typo cannot aim it elsewhere.
"""

import base64
import hashlib
import hmac
import http.client
import os
import re
import ssl
import struct
import time
import urllib.parse
from http.cookies import SimpleCookie

from rail import check

IP = "192.168.122.21"
HOST = "practice.lab.test"


def _totp(secret):
    key = base64.b32decode(secret)
    mac = hmac.new(key, struct.pack(">Q", int(time.time() // 30)), hashlib.sha1).digest()
    o = mac[-1] & 15
    return f"{(struct.unpack('>I', mac[o : o + 4])[0] & 0x7FFFFFFF) % 10**6:06d}"


class _Conn(http.client.HTTPSConnection):
    def connect(self):
        http.client.HTTPConnection.connect(self)
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # the lab CA is Caddy's internal one
        self.sock = ctx.wrap_socket(self.sock, server_hostname=HOST)


class Resp:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")

    def header(self, name):
        return self.headers.get(name.lower())


class Session:
    def __init__(self, ip=IP, host=HOST, tls=True, port=None):
        self.ip = check(ip)
        self.host, self.tls = host, tls
        self.port = port or (443 if tls else 8000)
        self.cookies = {}

    def request(self, method, path, data=None, headers=None, form=None, timeout=15):
        hdrs = {"Host": self.host, "User-Agent": "pt/1"}
        if self.cookies:
            hdrs["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form).encode()
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        elif data is not None:
            body = data if isinstance(data, bytes) else data.encode()
        hdrs.update(headers or {})
        conn = (_Conn if self.tls else http.client.HTTPConnection)(
            self.ip, self.port, timeout=timeout
        )
        try:
            conn.request(method, path, body=body, headers=hdrs)
            r = conn.getresponse()
            raw = r.read()
            headers_out = {}
            for k, v in r.getheaders():
                if k.lower() == "set-cookie":
                    c = SimpleCookie()
                    c.load(v)
                    for name, morsel in c.items():
                        self.cookies[name] = morsel.value
                        if morsel.value == "" or morsel["max-age"] == "0":
                            self.cookies.pop(name, None)
                headers_out.setdefault(k.lower(), v)
            return Resp(r.status, headers_out, raw)
        finally:
            conn.close()

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def csrf(self):
        if "csrftoken" not in self.cookies:
            self.get("/accounts/login/")
        return self.cookies["csrftoken"]

    def post(self, path, form, headers=None, **kw):
        token = kw.pop("token", None) or self.csrf()
        f = dict(form)
        f.setdefault("csrfmiddlewaretoken", token)
        h = {"Referer": f"{'https' if self.tls else 'http'}://{self.host}{path}"}
        h.update(headers or {})
        return self.request("POST", path, form=f, headers=h, **kw)

    def upload(self, path, fields, files, token=None):
        """POST multipart/form-data. files: {field: (filename, bytes, content_type)}."""
        boundary = "----ptboundary7MA4YWxkTrZu0gW"
        parts = []
        for k, v in {**fields, "csrfmiddlewaretoken": token or self.csrf()}.items():
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
            )
        for k, (fn, content, ctype) in files.items():
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
                + content
                + b"\r\n"
            )
        parts.append(f"--{boundary}--\r\n".encode())
        h = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Referer": f"https://{self.host}/",
        }
        return self.request("POST", path, data=b"".join(parts), headers=h, timeout=120)

    def login(self, username, password, headers=None):
        self.get("/accounts/login/")
        r = self.post(
            "/accounts/login/", {"username": username, "password": password}, headers=headers
        )
        secret = os.environ.get("PT_TOTP_SECRET")
        loc = r.header("location") or ""
        if secret and r.status == 302 and "verify" in loc:
            r = self.post(loc, {"code": _totp(secret)})
        return r

    def final(self, path, hops=5):
        """GET following redirects; returns the last response and the path it ended on."""
        r = self.get(path)
        for _ in range(hops):
            loc = r.header("location")
            if r.status in (301, 302, 303, 307, 308) and loc:
                loc = urllib.parse.urlparse(loc)
                path = loc.path + (f"?{loc.query}" if loc.query else "")
                r = self.get(path)
            else:
                break
        return r, path


def form_fields(html):
    return dict(re.findall(r'name="([^"]+)"[^>]*value="([^"]*)"', html))
