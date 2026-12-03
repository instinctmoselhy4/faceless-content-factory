"""Instagram publishing, wired to approvals.

Publishing is allowed only when the approval is valid: the approval row
exists, its status is "approved", and is_approval_valid() still holds
against the current (sha256, script version, caption version), and the
video status is "ready-for-review". Anything else is refused before any
API call. Silence is never approval; a stale approval is never published.

Flow: create a Reels container from the video's public URL -> poll its
status until FINISHED (once a minute in real runs, max ~5 min) -> publish
-> record the publish_log row. Never publish before FINISHED. A container
that reports ERROR or EXPIRED sends the video to needs_review and is
never published. A poll that runs out of attempts leaves the container
recorded so a later run resumes polling it instead of creating a new one.

Idempotency: publish_log.decision_id is UNIQUE. A second publish attempt
for an already-published decision returns the stored outcome and makes
no API call. A failed attempt may be retried: the same row is updated,
never duplicated.

The public video_url comes from config/env only
(INSTAGRAM_VIDEO_URL_BASE joined with the video filename). No hosting
account is created here and no URL is hardcoded; a video with no
configured public URL is refused, naming the missing setting.
"""

from __future__ import annotations

import json
import os
import time

from .approval import is_approval_valid
from .db import Repository, utcnow
from .instagram import (
    STATUS_ERROR,
    STATUS_EXPIRED,
    STATUS_FINISHED,
    STATUS_IN_PROGRESS,
    STATUS_PUBLISHED,
    InstagramError,
)

DEFAULT_POLL_INTERVAL_S = 60
DEFAULT_MAX_POLLS = 5
VIDEO_URL_BASE_ENV = "INSTAGRAM_VIDEO_URL_BASE"


class PublishError(ValueError):
    pass


def _fail(repo: Repository, video_id: int, decision_id: str, reason: str,
          container_id: str = None, public_url: str = None) -> dict:
    """Record a terminal publish failure: video to needs_review, error
    row, publish_log row marked failed. Never publishes."""
    repo.add_error("publish", reason)
    repo.set_video_status(video_id, "needs_review")
    row = repo.get_publish_log_by_decision(decision_id)
    error_json = json.dumps({"reason": reason}, ensure_ascii=False)
    if row is not None:
        repo.update_publish_log(
            decision_id, "failed", container_id=container_id,
            public_url=public_url, error_json=error_json)
    else:
        repo.add_publish_log(
            video_id, decision_id, "instagram", "failed",
            container_id=container_id, public_url=public_url,
            error_json=error_json)
    return {
        "video_id": video_id,
        "decision_id": decision_id,
        "status": "failed",
        "container_id": container_id,
        "instagram_media_id": None,
        "public_url": public_url,
        "caption_version": None,
        "reason": reason,
        "polls": None,
    }


def _binding(repo: Repository, video_id: int) -> dict:
    """Current bound values for a video, as the DB sees them now."""
    video = repo.get_video(video_id)
    if video is None:
        raise PublishError(f"unknown video: {video_id}")
    script = repo.get_latest_script(video_id)
    if script is None:
        raise PublishError(f"video {video_id} has no script recorded")
    caption = repo.get_latest_caption(video_id)
    caption_version = caption["version"] if caption is not None else None
    return {
        "video": video,
        "sha256": video["sha256"],
        "script_version": script["version"],
        "caption_version": caption_version,
        "caption": caption,
    }


def _caption_text(binding: dict) -> str:
    """Publish caption: latest caption text + hashtags, or the title."""
    caption = binding["caption"]
    if caption is None:
        return binding["video"]["title"]
    text = caption["text"]
    hashtags = caption["hashtags"]
    if hashtags:
        return f"{text}\n{hashtags}"
    return text


def _stored_outcome(repo: Repository, row) -> dict:
    return {
        "video_id": row["video_id"],
        "decision_id": row["decision_id"],
        "status": "already_published",
        "container_id": row["container_id"],
        "instagram_media_id": row["instagram_media_id"],
        "public_url": row["public_url"],
        "caption_version": None,
        "reason": None,
    }


def publish_video(repo: Repository, client, video_id: int,
                  video_url_base: str = None,
                  poll_interval_s: int = DEFAULT_POLL_INTERVAL_S,
                  max_polls: int = DEFAULT_MAX_POLLS,
                  sleep=time.sleep) -> dict:
    """Publish one approved video to Instagram Reels.

    Gate refusals raise PublishError before any API call. A completed
    flow returns an outcome dict: published | failed | poll_timeout |
    already_published.
    """
    binding = _binding(repo, video_id)
    video = binding["video"]

    # Idempotency first: an already-published video returns its stored
    # outcome and makes no API call.
    published_row = repo.get_publish_log_by_video(video_id)
    if published_row is not None and published_row["status"] == "published":
        return _stored_outcome(repo, published_row)

    approval = repo.get_approval_by_video(video_id)
    if approval is None:
        raise PublishError(
            f"video {video_id} has no approval; it cannot be published")
    decision_id = approval["decision_id"]
    if approval["status"] != "approved":
        raise PublishError(
            f"video {video_id} approval is {approval['status']}, "
            "not approved; refusing to publish")
    if video["status"] != "ready-for-review":
        raise PublishError(
            f"video {video_id} status is {video['status']}, "
            "not ready-for-review; refusing to publish")
    if not is_approval_valid(
            repo, decision_id, video_id, binding["sha256"],
            binding["script_version"], binding["caption_version"]):
        raise PublishError(
            f"video {video_id} approval {decision_id} is stale: the video, "
            "script or caption changed since approval; refusing to publish")

    asset = repo.get_asset(video_id, "video")
    if asset is None or not asset["local_path"]:
        raise PublishError(
            f"video {video_id} has no recorded video file")
    if not os.path.isfile(asset["local_path"]):
        raise PublishError(
            f"video file for video {video_id} is missing: "
            f"{asset['local_path']}")

    base = video_url_base or os.environ.get(VIDEO_URL_BASE_ENV)
    if not base:
        raise PublishError(
            "no public video URL is configured: set "
            f"{VIDEO_URL_BASE_ENV} (a public base URL the Instagram "
            "fetcher can GET the video from) or pass --video-url-base")
    public_url = base.rstrip("/") + "/" + os.path.basename(
        asset["local_path"])
    caption_text = _caption_text(binding)

    # Container: resume a recorded one, retry after a failure, or create.
    row = repo.get_publish_log_by_decision(decision_id)
    container_id = None
    if row is not None and row["status"] == "container_created" \
            and row["container_id"]:
        container_id = row["container_id"]
    else:
        try:
            container_id = client.create_container(
                public_url, caption_text)
        except InstagramError as exc:
            return _fail(repo, video_id, decision_id,
                         f"create container failed: {exc}",
                         public_url=public_url)
        if row is not None:
            repo.update_publish_log(
                decision_id, "container_created",
                container_id=container_id, public_url=public_url,
                error_json=None)
        else:
            repo.add_publish_log(
                video_id, decision_id, "instagram", "container_created",
                container_id=container_id, public_url=public_url)

    # Poll until FINISHED. Never publish before FINISHED.
    polls = 0
    while True:
        try:
            status = client.container_status(container_id)
        except InstagramError as exc:
            return _fail(repo, video_id, decision_id,
                         f"container status failed: {exc}",
                         container_id=container_id, public_url=public_url)
        polls += 1
        if status == STATUS_FINISHED:
            break
        if status in (STATUS_ERROR, STATUS_EXPIRED):
            return _fail(
                repo, video_id, decision_id,
                f"container {container_id} reported {status}; "
                "the video was not published",
                container_id=container_id, public_url=public_url)
        if status == STATUS_PUBLISHED:
            return _fail(
                repo, video_id, decision_id,
                f"container {container_id} is already PUBLISHED; its "
                "media id is unknown, so this run cannot record it — "
                "resolve manually",
                container_id=container_id, public_url=public_url)
        if status != STATUS_IN_PROGRESS:
            return _fail(
                repo, video_id, decision_id,
                f"container {container_id} reported unknown status "
                f"{status!r}; the video was not published",
                container_id=container_id, public_url=public_url)
        if polls >= max_polls:
            return {
                "video_id": video_id,
                "decision_id": decision_id,
                "status": "poll_timeout",
                "container_id": container_id,
                "instagram_media_id": None,
                "public_url": public_url,
                "caption_version": binding["caption_version"],
                "reason": f"container {container_id} still "
                          f"{STATUS_IN_PROGRESS} after {polls} polls; "
                          "run publish again to resume polling it",
                "polls": polls,
            }
        sleep(poll_interval_s)

    try:
        media_id = client.publish_container(container_id)
    except InstagramError as exc:
        return _fail(repo, video_id, decision_id,
                     f"publish container failed: {exc}",
                     container_id=container_id, public_url=public_url)

    repo.update_publish_log(
        decision_id, "published", container_id=container_id,
        instagram_media_id=media_id, public_url=public_url,
        published_at=utcnow(), error_json=None)
    repo.set_video_status(video_id, "published")
    return {
        "video_id": video_id,
        "decision_id": decision_id,
        "status": "published",
        "container_id": container_id,
        "instagram_media_id": media_id,
        "public_url": public_url,
        "caption_version": binding["caption_version"],
        "reason": None,
        "polls": polls,
    }


def publish_status(repo: Repository, video_id: int) -> dict:
    """Report a video's publish state and whether its approval is valid."""
    video = repo.get_video(video_id)
    if video is None:
        raise PublishError(f"unknown video: {video_id}")
    approval = repo.get_approval_by_video(video_id)
    row = repo.get_publish_log_by_video(video_id)
    valid = False
    if approval is not None:
        binding = _binding(repo, video_id)
        valid = is_approval_valid(
            repo, approval["decision_id"], video_id, binding["sha256"],
            binding["script_version"], binding["caption_version"])
    return {
        "video_id": video_id,
        "title": video["title"],
        "video_status": video["status"],
        "approval": {
            "decision_id": approval["decision_id"],
            "status": approval["status"],
        } if approval is not None else None,
        "approval_valid": valid,
        "publish": dict(row) if row is not None else None,
    }
