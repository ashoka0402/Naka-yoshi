"""Single-owner deployment boundary and bounded connection rate controls."""

import os
import secrets
from dataclasses import dataclass
from urllib.parse import urlsplit

LOCAL_ORIGINS = frozenset({"http://localhost:3000", "http://127.0.0.1:3000"})


@dataclass(frozen=True)
class Security:
    deployed: bool = False
    origin: str = ""
    proxy_token: str = ""

    @classmethod
    def from_environment(cls):
        mode = os.getenv("NAKAYOSHI_DEPLOYMENT", "0")
        if mode == "0":
            return cls()
        if mode != "1":
            raise ValueError("invalid_deployment_mode")
        origin = os.getenv("NAKAYOSHI_PUBLIC_ORIGIN", "")
        token = os.getenv("NAKAYOSHI_PROXY_TOKEN", "")
        parsed = urlsplit(origin)
        if (
            parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.path or parsed.query or parsed.fragment
            or origin != f"https://{parsed.netloc}"
        ):
            raise ValueError("deployment_requires_exact_https_origin")
        if len(token) < 32 or not token.isascii() or not token.isalnum():
            raise ValueError("deployment_requires_strong_proxy_token")
        return cls(True, origin, token)

    def allows(self, headers, *, socket=False):
        origin = headers.get("origin")
        if self.deployed:
            return origin == self.origin and secrets.compare_digest(
                headers.get("x-nakayoshi-proxy-token", "").encode(),
                self.proxy_token.encode(),
            )
        return origin in LOCAL_ORIGINS or (origin is None and not socket)


class TokenBucket:
    def __init__(self, rate, capacity, now):
        self.rate = rate
        self.capacity = capacity
        self.tokens = capacity
        self.updated = now

    def take(self, now):
        self.tokens = min(
            self.capacity, self.tokens + max(0, now - self.updated) * self.rate
        )
        self.updated = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True
