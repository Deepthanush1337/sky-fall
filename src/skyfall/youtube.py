"""Resolve explicit YouTube music requests without sending screenshots to a planner."""

import asyncio
import json
import re
from urllib.parse import parse_qs, urlsplit

import httpx


def song_query(search_url: str) -> str:
    query = parse_qs(urlsplit(search_url).query)["search_query"][0]
    query = re.sub(r"^(?:the |a )?(?:song|track|music video)\b[ ,:]*", "", query, flags=re.I)
    return query.strip(' ,."')


def select_video(page: str, query: str) -> str | None:
    """Only accept regular, finite-duration videos from official artist channels."""
    marker = "var ytInitialData = "
    if marker not in page:
        return None
    data, _ = json.JSONDecoder().raw_decode(page.partition(marker)[2].lstrip())
    sections = data["contents"]["twoColumnSearchResultsRenderer"]["primaryContents"]["sectionListRenderer"]["contents"]
    words = set(re.findall(r"\w+", query.casefold())) - {"by", "song", "the", "please", "official"}
    generic = query.casefold() in {"", "music", "songs", "some music", "some songs", "something"}
    if not words and not generic:
        return None
    for section in sections:
        for item in section.get("itemSectionRenderer", {}).get("contents", []):
            video = item.get("videoRenderer")
            if not video or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video.get("videoId", "")):
                continue
            if not any(
                b.get("metadataBadgeRenderer", {}).get("style") == "BADGE_STYLE_TYPE_VERIFIED_ARTIST"
                for b in video.get("ownerBadges", [])
            ):
                continue
            if not re.fullmatch(r"\d{1,2}:\d\d", video.get("lengthText", {}).get("simpleText", "")):
                continue
            title = " ".join(r.get("text", "") for r in video["title"]["runs"]).casefold()
            artist = video["ownerText"]["runs"][0]["text"].casefold()
            if generic or words <= set(re.findall(r"\w+", title + " " + artist)):
                return "https://www.youtube.com/watch?v=" + video["videoId"]
    return None


async def resolve(search_url: str) -> str | None:
    query = song_query(search_url)
    try:
        async with asyncio.timeout(25), httpx.AsyncClient(timeout=18) as client:
            async with client.stream(
                "GET", "https://www.youtube.com/results", params={"search_query": query or "music"}
            ) as response:
                response.raise_for_status()
                body = bytearray()
                async for block in response.aiter_bytes():
                    if len(body) + len(block) > 5_000_000:
                        return None
                    body.extend(block)
        return select_video(body.decode(), query)
    except (TimeoutError, httpx.HTTPError, ValueError, IndexError, KeyError, TypeError, AttributeError, RecursionError):
        return None
