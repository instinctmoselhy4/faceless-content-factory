"""Instagram Graph API client for Reels publishing.

Flow (Phase 2 §7.2, Meta Graph API):
  1. POST /{ig-user-id}/media with media_type=REELS, video_url, caption
     (optional cover_url / thumb_offset / share_to_feed) -> container id.
  2. Poll GET /{container-id}?fields=status_code until FINISHED
     (IN_PROGRESS / FINISHED / ERROR / EXPIRED / PUBLISHED).
  3. POST /{ig-user-id}/media_publish with creation_id -> media id.
Never publish before FINISHED. Containers expire after 24 h.

Two clients implement InstagramClient:
- InstagramGraphClient: real Graph API calls over HTTPS (stdlib urllib
  only). The access token and IG user id are passed in, never stored in
  code. No call is made in tests except through a monkeypatched urlopen;
  the live test is out of scope for this phase.
- MockInstagramClient (in factory.mocks): deterministic in-memory
  stand-in with a scriptable container lifecycle.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod

INSTAGRAM_API_BASE = "https://graph.instagram.com"
API_VERSION = "v27.0"

# Container status values reported by the Graph API.
STATUS_IN_PROGRESS = "IN_PROGRESS"
STATUS_FINISHED = "FINISHED"
STATUS_ERROR = "ERROR"
STATUS_EXPIRED = "EXPIRED"
STATUS_PUBLISHED = "PUBLISHED"


class InstagramError(ValueError):
    pass


class InstagramClient(ABC):
    @abstractmethod
    def create_container(self, video_url: str, caption: str,
                         cover_url: str = None, thumb_offset: int = None,
                         share_to_feed: bool = None) -> str:
        """Create a Reels container. Returns the container id."""

    @abstractmethod
    def container_status(self, container_id: str) -> str:
        """Return the container's status_code."""

    @abstractmethod
    def publish_container(self, container_id: str) -> str:
        """Publish a FINISHED container. Returns the media id."""

    @abstractmethod
    def get_media(self, media_id: str) -> dict:
        """Return the published media's fields."""


class InstagramGraphClient(InstagramClient):
    """Real Graph API client (stdlib urllib). One instance per token."""

    def __init__(self, access_token: str, ig_user_id: str):
        if not access_token:
            raise InstagramError("an Instagram access token is required")
        if not ig_user_id:
            raise InstagramError("an Instagram user id is required")
        self._token = access_token
        self._user_id = ig_user_id

    # -- low level --------------------------------------------------------
    def _url(self, path: str) -> str:
        return f"{INSTAGRAM_API_BASE}/{API_VERSION}{path}"

    def _request(self, method: str, path: str, params: dict):
        """One Graph API call. Token travels as an access_token param,
        the documented Graph API pattern. GET params go in the query
        string; POST params go in a form-encoded body. Returns the
        decoded result."""
        body = dict(params)
        body["access_token"] = self._token
        url = self._url(path)
        data = None
        headers = {}
        if method == "GET":
            url = url + "?" + urllib.parse.urlencode(body)
        else:
            data = urllib.parse.urlencode(body).encode("utf-8")
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
        request = urllib.request.Request(
            url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                error_body = json.loads(exc.read().decode("utf-8"))
                detail = error_body.get("error", {}).get("message", "")
            except Exception:
                pass
            raise InstagramError(
                f"Instagram {path} failed: HTTP {exc.code}"
                + (f" — {detail}" if detail else "")) from exc
        except urllib.error.URLError as exc:
            raise InstagramError(f"Instagram {path} failed: {exc}") from exc
        if not isinstance(payload, dict) or "error" in payload:
            message = ""
            if isinstance(payload, dict):
                message = payload.get("error", {}).get("message", "")
            raise InstagramError(
                f"Instagram {path} failed"
                + (f": {message}" if message else ""))
        return payload

    # -- InstagramClient ----------------------------------------------------
    def create_container(self, video_url: str, caption: str,
                         cover_url: str = None, thumb_offset: int = None,
                         share_to_feed: bool = None) -> str:
        params = {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
        }
        if cover_url is not None:
            params["cover_url"] = cover_url
        if thumb_offset is not None:
            params["thumb_offset"] = str(thumb_offset)
        if share_to_feed is not None:
            params["share_to_feed"] = "true" if share_to_feed else "false"
        result = self._request(
            "POST", f"/{self._user_id}/media", params)
        if "id" not in result:
            raise InstagramError(
                f"Instagram create container returned no id: {result!r}")
        return str(result["id"])

    def container_status(self, container_id: str) -> str:
        result = self._request(
            "GET", f"/{container_id}",
            {"fields": "status_code"})
        if "status_code" not in result:
            raise InstagramError(
                "Instagram container status returned no status_code: "
                f"{result!r}")
        return str(result["status_code"])

    def publish_container(self, container_id: str) -> str:
        result = self._request(
            "POST", f"/{self._user_id}/media_publish",
            {"creation_id": container_id})
        if "id" not in result:
            raise InstagramError(
                f"Instagram publish returned no id: {result!r}")
        return str(result["id"])

    def get_media(self, media_id: str) -> dict:
        return self._request(
            "GET", f"/{media_id}",
            {"fields": "id,media_type,media_url,permalink,timestamp"})
