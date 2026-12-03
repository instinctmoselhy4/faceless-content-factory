"""Deterministic mock providers. No network, no randomness.

Every mock derives its output from a SHA-256 of its input, so the same
input always produces the same output — reruns are identical.
"""

from __future__ import annotations

import hashlib

from .interfaces import (
    ApprovalChannel,
    LLMProvider,
    MusicProvider,
    Publisher,
    StockProvider,
    StorageHost,
    TTSProvider,
)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class MockLLM(LLMProvider):
    def generate(self, prompt: str) -> str:
        return f"mock-text:{_digest(prompt)[:16]}"


class MockTTS(TTSProvider):
    def synthesize(self, text: str, voice: str) -> bytes:
        return b"MOCK-AUDIO:" + _digest(f"{voice}:{text}").encode("ascii")


class MockStock(StockProvider):
    def search(self, query: str) -> list:
        digest = _digest(query)[:12]
        return [
            {
                "id": f"mock-stock-{digest}",
                "provider": "mock-stock",
                "url": f"https://example.invalid/stock/{digest}.mp4",
                "licence": "mock-licence",
            }
        ]


class MockMusic(MusicProvider):
    def search(self, mood: str) -> list:
        digest = _digest(mood)[:12]
        return [
            {
                "id": f"mock-music-{digest}",
                "provider": "mock-music",
                "url": f"https://example.invalid/music/{digest}.mp3",
                "licence": "mock-licence-cc0",
            }
        ]


class MockStorage(StorageHost):
    def upload(self, local_path: str, key: str) -> str:
        return f"https://example.invalid/hosted/{key}"


class MockPublisher(Publisher):
    def publish(self, video_url: str, caption: str) -> str:
        return f"mock-media-{_digest(video_url + caption)[:12]}"


class MockApprovalChannel(ApprovalChannel):
    """In-memory outbox only. No messaging code in this phase."""

    def __init__(self):
        self.sent: list = []

    def send_for_review(self, video_id: int, summary: str) -> str:
        message_id = f"mock-message-{video_id}-{len(self.sent) + 1}"
        self.sent.append(
            {"message_id": message_id, "video_id": video_id, "summary": summary}
        )
        return message_id
