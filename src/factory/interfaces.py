"""Abstract provider interfaces.

Core code imports these interfaces only — never a concrete service.
Every implementation in this phase is a deterministic mock (mocks.py).
No third-party service SDK is imported anywhere in the core.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class LLMProvider(ABC):
    @abstractmethod
    def generate(self, prompt: str) -> str:
        """Return generated text for a prompt. No network in this phase."""


class TTSProvider(ABC):
    @abstractmethod
    def synthesize(self, text: str, voice: str) -> bytes:
        """Return audio bytes for text in the given voice."""


class StockProvider(ABC):
    @abstractmethod
    def search(self, query: str) -> list:
        """Return a list of stock asset records for a query."""


class MusicProvider(ABC):
    @abstractmethod
    def search(self, mood: str) -> list:
        """Return a list of licensed music track records for a mood."""


class StorageHost(ABC):
    @abstractmethod
    def upload(self, local_path: str, key: str) -> str:
        """Upload a file and return its public URL."""


class Publisher(ABC):
    @abstractmethod
    def publish(self, video_url: str, caption: str) -> str:
        """Publish a video from a public URL. Returns the platform media id."""


class ApprovalChannel(ABC):
    @abstractmethod
    def send_for_review(self, video_id: int, summary: str) -> str:
        """Send a video for human review. Returns a message id."""
