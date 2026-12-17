#!/usr/bin/env python3
"""
render-nasa-apod.py
Fetches the latest Astronomy Picture of the Day (APOD) from the pre-normalized
Cloudflare R2 Edge endpoint (https://apod-data.thomasmeyer.space/v1/latest.json)
with automatic fallback to NASA Science's REST API, and appends clean, GitHub
Camo-safe Markdown to the target staging file.
"""

from __future__ import annotations

import html as html_module
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

EDGE_LATEST_ENDPOINT: str = "https://apod-data.thomasmeyer.space/v1/latest.json"
NASA_FALLBACK_ENDPOINT: str = (
    "https://science.nasa.gov/wp-json/wp/v2/apod-basic?per_page=1"
)
OBSERVATORY_URL: str = "https://apod.thomasmeyer.space"
USER_AGENT: str = "GitHubActions-README-Update/1.1"
GITHUB_CAMO_MAX_WIDTH: int = 900
APOD_TZ = ZoneInfo("America/New_York")

DYNAMIC_IMAGE_HOST: str = "assets.science.nasa.gov/dynamicimage/"
UNUSABLE_FRAGMENTS: tuple[str, ...] = (
    "news-thumbnail.png",
    "/jcr:content/renditions/",
)


def get_apod_today_iso() -> str:
    """Return today's YYYY-MM-DD in NASA APOD's America/New_York timezone."""
    return datetime.now(APOD_TZ).strftime("%Y-%m-%d")


def is_unusable_image_url(url: str) -> bool:
    """Return True if url is empty or points to a placeholder/48x48 thumbnail."""
    if not url:
        return True
    lower = url.lower()
    return any(frag in lower for frag in UNUSABLE_FRAGMENTS)


def promote_and_size_image_url(url: str, max_width: int = GITHUB_CAMO_MAX_WIDTH) -> str:
    """
    Promote NASA AEM /content/dam/ master or rendition URLs to CloudFront
    /dynamicimage/assets/ and clamp width to `max_width` so images stay well
    under GitHub Camo's 5 MB proxy limit and timeout window.
    """
    if not url:
        return ""

    candidate = url.strip()
    if candidate.startswith("//"):
        candidate = f"https:{candidate}"

    rendition_match = re.match(
        r"^https?://assets\.science\.nasa\.gov/content/dam/(.+?)/jcr:content/renditions/.+$",
        candidate,
        flags=re.IGNORECASE,
    )
    if rendition_match:
        candidate = (
            f"https://assets.science.nasa.gov/dynamicimage/assets/"
            f"{rendition_match.group(1)}"
        )
    else:
        raw_dam_match = re.match(
            r"^https?://assets\.science\.nasa\.gov/content/dam/(.+\.(?:jpe?g|png|webp))(?:\?.*)?$",
            candidate,
            flags=re.IGNORECASE,
        )
        if raw_dam_match:
            candidate = (
                f"https://assets.science.nasa.gov/dynamicimage/assets/"
                f"{raw_dam_match.group(1)}"
            )

    if DYNAMIC_IMAGE_HOST not in candidate:
        return candidate

    base_path = candidate.split("?", 1)[0]
    if base_path.lower().endswith(".gif"):
        return candidate

    width_match = re.search(r"[?&]w=(\d+)", candidate)
    if width_match and 0 < int(width_match.group(1)) <= max_width:
        return candidate

    return f"{base_path}?w={max_width}&fit=clip"


def extract_youtube_thumbnail(embed_url: str) -> str:
    """Derive a clean YouTube thumbnail URL from an embed or short URL."""
    if not embed_url:
        return ""
    match = re.search(
        r"(?:youtube(?:-nocookie)?\.com/embed/|youtu\.be/)([a-zA-Z0-9_-]{11})",
        embed_url,
        flags=re.IGNORECASE,
    )
    return f"https://i.ytimg.com/vi/{match.group(1)}/hqdefault.jpg" if match else ""


def clean_html_explanation(raw_html: str) -> str:
    """Strip HTML tags, trailing gallery/footer notices, and normalize whitespace."""
    if not raw_html:
        return ""

    # Remove leading Explanation: header if present
    text: str = re.sub(
        r"^\s*<[^>]+>\s*Explanation:?\s*</[^>]+>\s*",
        "",
        raw_html,
        flags=re.IGNORECASE,
    )

    # Strip trailing metadata blocks (Tomorrow's picture, Gallery, Your Sky Surprise, APOD notices)
    text = re.split(
        r"(?:<br\s*/?>\s*)+<(?:strong|b)>\s*(?:Tomorrow['’]s picture|Gallery|Your Sky Surprise|APOD)\b",
        text,
        flags=re.IGNORECASE,
    )[0]

    # Convert line breaks and paragraph tags into newlines
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</p>\s*<p[^>]*>", "\n\n", text, flags=re.IGNORECASE)

    # Strip remaining HTML tags and unescape HTML entities
    text = html_module.unescape(re.sub(r"<[^>]+>", "", text))

    # Normalize non-breaking spaces and excessive whitespace
    text = text.replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    # Also guard plain-text inputs that still carry a trailing Gallery/Sky Surprise block
    text = re.sub(
        r"\s+(?:Gallery|Your Sky Surprise):\s[\s\S]*$",
        "",
        text,
        flags=re.IGNORECASE,
    )

    return text.strip()


def fetch_json(url: str) -> object | None:
    """Fetch JSON from url with explicit User-Agent and timeout."""
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        print(f"Notice: Failed to fetch {url} ({exc}).", file=sys.stderr)
        return None


def normalize_edge_record(record: dict) -> dict[str, str]:
    """Map an ApodRecordV1 object from apod-data.thomasmeyer.space for README display."""
    media_type = str(record.get("mediaType") or "image").lower()
    raw_preview = (
        record.get("imageUrl")
        or record.get("posterUrl")
        or record.get("thumbUrl")
        or ""
    )
    image_url = (
        promote_and_size_image_url(str(raw_preview))
        if raw_preview and not is_unusable_image_url(str(raw_preview))
        else ""
    )
    return {
        "date": str(record.get("date") or "").strip(),
        "title": str(record.get("title") or "NASA Astronomy Picture of the Day").strip(),
        "media_type": media_type,
        "image_url": image_url,
        "permalink": str(record.get("permalink") or OBSERVATORY_URL).strip(),
        "explanation": clean_html_explanation(str(record.get("explanation") or "")),
        "credit": str(record.get("credit") or "").strip(),
    }


def normalize_nasa_fallback(item: dict) -> dict[str, str]:
    """Normalize a raw NASA WordPress apod-basic item if Edge is unavailable."""
    basic_html = str(item.get("basic_html") or "")
    img_match = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', basic_html, re.IGNORECASE)
    iframe_match = re.search(
        r'<iframe[^>]+src=["\']([^"\']+)["\']', basic_html, re.IGNORECASE
    )
    video_match = re.search(
        r'<source[^>]+src=["\']([^"\']+)["\']', basic_html, re.IGNORECASE
    )

    raw_hd = str(item.get("hdurl") or "").strip()
    html_img = img_match.group(1).strip() if img_match else ""
    iframe_url = iframe_match.group(1).strip() if iframe_match else ""

    media_type = str(item.get("media_type") or "image").lower()
    if video_match:
        media_type = "video"
    elif iframe_url:
        media_type = "iframe"

    preview = ""
    for candidate in (raw_hd, html_img):
        if not candidate:
            continue
        if is_unusable_image_url(candidate):
            promoted = promote_and_size_image_url(candidate)
            if promoted and not is_unusable_image_url(promoted):
                preview = promoted
                break
        else:
            preview = promote_and_size_image_url(candidate)
            break

    if not preview and iframe_url:
        preview = extract_youtube_thumbnail(iframe_url)

    title = html_module.unescape(
        str(item.get("title") or "NASA Astronomy Picture of the Day")
    ).strip()

    return {
        "date": str(item.get("date") or "").strip(),
        "title": title,
        "media_type": media_type,
        "image_url": preview,
        "permalink": str(item.get("permalink") or item.get("url") or OBSERVATORY_URL).strip(),
        "explanation": clean_html_explanation(str(item.get("explanation") or "")),
        "credit": "",
    }


def fetch_latest_apod() -> dict[str, str] | None:
    """
    Prefer the pre-normalized Cloudflare R2 Edge record (`v1/latest.json`),
    falling back to NASA Science directly if Edge is unreachable or behind today.
    """
    today_iso = get_apod_today_iso()
    edge_data = fetch_json(EDGE_LATEST_ENDPOINT)
    edge_record = (
        normalize_edge_record(edge_data)
        if isinstance(edge_data, dict) and edge_data.get("date")
        else None
    )

    if edge_record and edge_record["date"] >= today_iso:
        return edge_record

    nasa_data = fetch_json(NASA_FALLBACK_ENDPOINT)
    if isinstance(nasa_data, list) and len(nasa_data) > 0 and isinstance(nasa_data[0], dict):
        nasa_record = normalize_nasa_fallback(nasa_data[0])
        if not edge_record or nasa_record["date"] > edge_record["date"]:
            return nasa_record

    return edge_record


def render_apod(target_file: str) -> None:
    """Fetch APOD and write/append markdown to target_file."""
    record = fetch_latest_apod()
    if not record:
        print("Notice: Unable to fetch NASA APOD from Edge or Origin. Skipping section.", file=sys.stderr)
        return

    title = record["title"]
    media_type = record["media_type"]
    image_url = record["image_url"]
    permalink = record["permalink"]
    explanation = record["explanation"]
    credit = record["credit"]

    # Check whether the target staging file already has content (e.g. Notable Date leads)
    has_prior_content: bool = os.path.exists(target_file) and os.path.getsize(target_file) > 0

    now_utc: str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    lines: list[str] = []

    if has_prior_content:
        lines.append("")
        lines.append("---")
        lines.append("")
        lines.append("## NASA Astronomy Picture of the Day")
    else:
        lines.append("# NASA Astronomy Picture of the Day")
        lines.append("")
        lines.append(f"_Updated: {now_utc}_")

    lines.append("")
    lines.append(f"### {title}")
    lines.append("")

    if media_type in ("video", "iframe"):
        if image_url:
            lines.append(f"[![{title}]({image_url})]({permalink})")
            lines.append("")
        lines.append(f"▶️ _[Watch today's Astronomy Video on NASA Science]({permalink})_")
        lines.append("")
    else:
        if image_url:
            lines.append(f"![{title}]({image_url})")
            lines.append("")

    if credit:
        lines.append(f"_{credit}_")
        lines.append("")

    if explanation:
        lines.append(explanation)
        lines.append("")

    lines.append(
        f"_[Explore 31 years of APOD in the Chronological Observatory]({OBSERVATORY_URL})_"
    )
    lines.append("")

    content: str = "\n".join(lines) + "\n"

    with open(target_file, "a", encoding="utf-8") as f:
        f.write(content)

    print(f"Rendered NASA APOD: '{title}' ({record['date']}, {media_type}) to {target_file}")


def main() -> None:
    target: str = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("TARGET_FILE", "README.md")
    render_apod(target)


if __name__ == "__main__":
    main()
