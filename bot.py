#!/usr/bin/env python3
"""Poll configured news feeds and post new headlines to country Discord channels."""
from __future__ import annotations

import hashlib
import html
import json
import logging
import os
import re
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urldefrag, urljoin, urlsplit, urlunsplit

import feedparser
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
SOURCES_FILE = ROOT / "config" / "sources.json"
STATE_FILE = ROOT / "state" / "seen.json"
DISCORD_API = "https://discord.com/api/v10"
USER_AGENT = "GlobalNewsDiscordBot/1.0 (+https://github.com/)"
MAX_MESSAGE_LENGTH = 2000
MAX_STORED_IDS = 50000
FETCH_TIMEOUT = 25

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("newsbot")


def canonicalize_url(url: str) -> str:
    """Remove fragments and common tracking parameters for duplicate detection."""
    url = html.unescape((url or "").strip())
    url, _fragment = urldefrag(url)
    parsed = urlsplit(url)
    tracking = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref", "source"}
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in tracking and not key.lower().startswith("utm_")
    ]
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit(
        (parsed.scheme.lower(), parsed.netloc.lower(), path, urlencode(sorted(query)), "")
    )


def item_id(country: str, url: str) -> str:
    canonical = canonicalize_url(url)
    return hashlib.sha256(f"{country}|{canonical}".encode("utf-8")).hexdigest()


def clean_text(value: Any) -> str:
    text = html.unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    # Suppress accidental Discord mention syntax from external headlines.
    text = re.sub(
        r"@(everyone|here)\b",
        lambda match: "@" + chr(0x200B) + match.group(1),
        text,
        flags=re.IGNORECASE,
    )
    return text


def to_epoch(value: Any) -> int | None:
    if value is None:
        return None
    try:
        if hasattr(value, "tm_year"):
            return int(datetime(*value[:6], tzinfo=timezone.utc).timestamp())
        if isinstance(value, (int, float)):
            return int(value)
        parsed = parsedate_to_datetime(str(value))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp())
    except (TypeError, ValueError, OverflowError):
        return None


def extract_rss_items(source: dict[str, Any], response: requests.Response) -> list[dict[str, Any]]:
    parsed = feedparser.parse(response.content)
    if parsed.bozo and not parsed.entries:
        raise ValueError(f"RSS/Atom XML could not be parsed: {parsed.bozo_exception}")

    items: list[dict[str, Any]] = []
    for entry in parsed.entries:
        title = clean_text(entry.get("title"))
        link = html.unescape(str(entry.get("link") or entry.get("id") or "").strip())
        if not title or not link.startswith(("http://", "https://")):
            continue
        published = to_epoch(
            entry.get("published_parsed")
            or entry.get("updated_parsed")
            or entry.get("published")
            or entry.get("updated")
        )
        items.append(make_item(source, title, link, published))
    return items


def extract_html_items(source: dict[str, Any], response: requests.Response) -> list[dict[str, Any]]:
    soup = BeautifulSoup(response.content, "html.parser")
    items: list[dict[str, Any]] = []
    for anchor in soup.select('a[href*="/newstream/"]'):
        title = clean_text(anchor.get_text(" ", strip=True))
        link = urljoin(source["url"], str(anchor.get("href", "")))
        if not title or not link.startswith(("http://", "https://")):
            continue
        items.append(make_item(source, title, link, None))
    return items


def make_item(
    source: dict[str, Any], title: str, link: str, published: int | None
) -> dict[str, Any]:
    return {
        "country": source["country"],
        "source_id": source["id"],
        "source_name": source["name"],
        "source_type": source["source_type"],
        "title": title,
        "url": link,
        "published": published,
    }


def poll_source(source: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str | None]:
    try:
        response = requests.get(
            source["url"],
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/html;q=0.9, */*;q=0.8",
            },
            timeout=FETCH_TIMEOUT,
        )
        response.raise_for_status()
        if source["format"] == "html":
            items = extract_html_items(source, response)
        else:
            items = extract_rss_items(source, response)
        # A source may occasionally list the same article more than once.
        unique: dict[str, dict[str, Any]] = {}
        for item in items:
            unique.setdefault(canonicalize_url(item["url"]), item)
        log.info("source=%s items=%d", source["id"], len(unique))
        return source, list(unique.values()), None
    except Exception as exc:  # one failing source must not block the other countries
        return source, [], f"{type(exc).__name__}: {exc}"


def load_sources() -> list[dict[str, Any]]:
    with SOURCES_FILE.open("r", encoding="utf-8") as file:
        config = json.load(file)
    return [source for source in config["sources"] if source.get("enabled", True)]


def load_state() -> dict[str, Any]:
    try:
        with STATE_FILE.open("r", encoding="utf-8") as file:
            state = json.load(file)
    except FileNotFoundError:
        state = {}
    state.setdefault("version", 1)
    state.setdefault("seen", [])
    state.setdefault("seeded_sources", [])
    state["seen"] = list(dict.fromkeys(state["seen"]))[-MAX_STORED_IDS:]
    state["seeded_sources"] = list(dict.fromkeys(state["seeded_sources"]))
    return state


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    state["seen"] = list(dict.fromkeys(state["seen"]))[-MAX_STORED_IDS:]
    fd, temporary = tempfile.mkstemp(prefix="seen-", suffix=".json", dir=STATE_FILE.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(state, file, ensure_ascii=False, indent=2)
            file.write("\n")
        os.replace(temporary, STATE_FILE)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def required_channel_envs(sources: list[dict[str, Any]]) -> set[str]:
    return {source["channel_env"] for source in sources}


def render_message(item: dict[str, Any], country_names: dict[str, str]) -> str:
    country = country_names.get(item["country"], item["country"])
    header = f"**{country}｜{item['source_type']}｜{item['source_name']}**"
    title = clean_text(item["title"])
    url = item["url"].replace(">", "%3E")
    timestamp = f"\n<t:{item['published']}:F>" if item.get("published") else ""
    fixed_length = len(header) + len(url) + len(timestamp) + 5
    title_budget = max(40, MAX_MESSAGE_LENGTH - fixed_length)
    if len(title) > title_budget:
        title = title[: title_budget - 1].rstrip() + "…"
    message = f"{header}\n{title}\n<{url}>{timestamp}"
    if len(message) > MAX_MESSAGE_LENGTH:
        raise ValueError("Rendered Discord message exceeds the 2,000-character limit")
    return message


def send_message(token: str, channel_id: str, content: str) -> bool:
    url = f"{DISCORD_API}/channels/{channel_id}/messages"
    headers = {"Authorization": f"Bot {token}", "Content-Type": "application/json"}
    body = {"content": content, "allowed_mentions": {"parse": []}}
    for attempt in range(8):
        try:
            response = requests.post(url, headers=headers, json=body, timeout=20)
        except requests.RequestException as exc:
            wait = min(2 ** attempt, 60)
            log.warning("Discord request error; retrying in %ss: %s", wait, exc)
            time.sleep(wait)
            continue
        if response.status_code in (200, 201):
            return True
        if response.status_code == 429:
            try:
                retry_after = float(response.json().get("retry_after", 2))
            except (ValueError, TypeError):
                retry_after = 2
            wait = max(1.0, min(retry_after, 300.0))
            log.warning("Discord rate limited; retrying in %.1fs", wait)
            time.sleep(wait)
            continue
        if response.status_code >= 500:
            wait = min(2 ** attempt, 60)
            log.warning("Discord HTTP %s; retrying in %ss", response.status_code, wait)
            time.sleep(wait)
            continue
        log.error("Discord rejected message: HTTP %s; response=%s", response.status_code, response.text[:500])
        return False
    log.error("Discord send failed after retries")
    return False


def main() -> int:
    try:
        sources = load_sources()
        with SOURCES_FILE.open("r", encoding="utf-8") as file:
            config = json.load(file)
        country_names = config["countries"]
    except Exception as exc:
        log.error("Could not load configuration: %s", exc)
        return 2

    dry_run = os.getenv("DRY_RUN", "false").lower() == "true"
    token = os.getenv("DISCORD_BOT_TOKEN", "")
    if not dry_run and not token:
        log.error("Missing required GitHub secret: DISCORD_BOT_TOKEN")
        return 2

    channel_ids: dict[str, str] = {}
    for env_name in required_channel_envs(sources):
        channel_ids[env_name] = os.getenv(env_name, "")
        if not dry_run and not channel_ids[env_name]:
            log.error("Missing required GitHub secret: %s", env_name)
            return 2

    if not sources:
        log.error("No enabled sources are configured")
        return 2

    with ThreadPoolExecutor(max_workers=min(8, len(sources))) as pool:
        results = list(pool.map(poll_source, sources))

    successful_sources = 0
    for source, _items, error in results:
        if error:
            log.warning("source=%s failed: %s", source["id"], error)
        else:
            successful_sources += 1
    if successful_sources == 0:
        log.error("All configured news sources failed; state was not changed")
        return 1

    state = load_state()
    seen = set(state["seen"])
    seeded = set(state["seeded_sources"])
    pending: list[dict[str, Any]] = []
    pending_ids: set[str] = set()
    newly_seeded = 0

    for source, items, error in results:
        if error:
            continue
        if source["id"] not in seeded:
            for item in items:
                key = item_id(item["country"], item["url"])
                if key not in seen:
                    state["seen"].append(key)
                    seen.add(key)
            seeded.add(source["id"])
            newly_seeded += 1
            log.info("source=%s bootstrapped without replaying existing entries", source["id"])
            continue
        for item in items:
            key = item_id(item["country"], item["url"])
            if key not in seen and key not in pending_ids:
                pending.append(item)
                pending_ids.add(key)

    state["seeded_sources"] = sorted(seeded)
    if newly_seeded:
        save_state(state)

    pending.sort(key=lambda item: (item.get("published") or int(time.time()), item["country"], item["source_id"]))
    sent = 0
    failed = 0
    for item in pending:
        key = item_id(item["country"], item["url"])
        channel_env = next(source["channel_env"] for source in sources if source["id"] == item["source_id"])
        content = render_message(item, country_names)
        if dry_run:
            print(f"--- DRY RUN [{channel_env}] ---\n{content}")
            ok = True
        else:
            ok = send_message(token, channel_ids[channel_env], content)
        if ok:
            state["seen"].append(key)
            seen.add(key)
            save_state(state)
            sent += 1
        else:
            failed += 1

    log.info(
        "poll complete: sources_ok=%d sources_total=%d new=%d sent=%d failed=%d newly_seeded=%d",
        successful_sources,
        len(sources),
        len(pending),
        sent,
        failed,
        newly_seeded,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
