"""Explicit local self-hosted media settings. Never auto-selects LiveKit Cloud."""

import os
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urlparse


@dataclass(frozen=True)
class MediaConfig:
    url: str
    api_key: str
    api_secret: str = field(repr=False)

    @classmethod
    def from_environment(cls) -> "MediaConfig":
        config = cls(
            os.getenv("LIVEKIT_URL", "ws://127.0.0.1:7880"),
            os.getenv("LIVEKIT_API_KEY", ""),
            os.getenv("LIVEKIT_API_SECRET", ""),
        )
        parsed = urlparse(config.url)
        if (
            parsed.scheme not in {"ws", "wss"}
            or parsed.hostname
            not in {
                "localhost",
                "127.0.0.1",
                "::1",
            }
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("only_loopback_media_is_supported")
        if not config.api_key or not config.api_secret:
            raise ValueError("livekit_credentials_not_configured")
        return config

    def token(self, room: str, identity: str) -> str:
        from livekit import api

        return (
            api.AccessToken(self.api_key, self.api_secret)
            .with_identity(identity)
            .with_ttl(timedelta(minutes=5))
            .with_grants(
                api.VideoGrants(
                    room_join=True,
                    room=room,
                    can_publish=True,
                    can_subscribe=True,
                    can_publish_data=False,
                    can_publish_sources=["microphone"],
                    can_update_own_metadata=False,
                )
            )
            .to_jwt()
        )

    def browser_join(self, room: str, incarnation: str) -> dict:
        return {
            "url": self.url,
            "token": self.token(room, f"human:{incarnation}"),
            "human_identity": f"human:{incarnation}",
            "worker_identity": f"worker:{incarnation}",
            "ttl_seconds": 300,
        }
