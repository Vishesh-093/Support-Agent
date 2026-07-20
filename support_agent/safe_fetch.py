from __future__ import annotations

import ipaddress
import socket
import urllib.request
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse


@dataclass(frozen=True)
class FetchResult:
    url: str
    content_type: str
    body: bytes


class SafeFetcher:
    def __init__(self, allowed_hosts: set[str], *, maximum_bytes: int = 500_000) -> None:
        self.allowed_hosts = {host.lower() for host in allowed_hosts}
        self.maximum_bytes = maximum_bytes

    def validate_url(self, url: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("only credential-free HTTPS URLs are allowed")
        host = parsed.hostname.lower()
        if host not in self.allowed_hosts:
            raise ValueError("host is not allowlisted")
        for info in socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM):
            address = ipaddress.ip_address(info[4][0])
            if not address.is_global:
                raise ValueError("URL resolves to a private, loopback or reserved address")
        return url

    def fetch(self, url: str) -> FetchResult:
        fetcher = self

        class RedirectHandler(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return super().redirect_request(req, fp, code, msg, headers, fetcher.validate_url(urljoin(req.full_url, newurl)))

        safe_url = self.validate_url(url)
        opener = urllib.request.build_opener(RedirectHandler())
        request = urllib.request.Request(safe_url, headers={"User-Agent": "Support-Agent/0.4", "Accept": "text/plain,text/html,application/json"})
        with opener.open(request, timeout=10) as response:
            content_type = response.headers.get_content_type()
            if content_type not in {"text/plain", "text/html", "application/json"}:
                raise ValueError("response content type is not allowed")
            body = response.read(self.maximum_bytes + 1)
            if len(body) > self.maximum_bytes:
                raise ValueError("response exceeds size limit")
            return FetchResult(response.geturl(), content_type, body)
