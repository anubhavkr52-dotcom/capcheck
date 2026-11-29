"""RSS & evergreen topic ingestion with deduplication for CapCheck."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

try:
    import feedparser
except ImportError:
    feedparser = None
import xml.etree.ElementTree as ET
import requests
from bs4 import BeautifulSoup


@dataclass
class TopicCandidate:
    topic_id: str
    title: str
    category: str
    source_name: str
    source_url: str
    summary: str
    raw_context: str
    is_evergreen: bool = False
    score: float = 0.0


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9\s]", "", title.lower()).strip()


def make_topic_id(title: str, source_url: str) -> str:
    seed = f"{normalize_title(title)}::{source_url.strip()}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def load_history(history_path: Path) -> dict[str, Any]:
    if not history_path.exists():
        return {"published": []}
    return json.loads(history_path.read_text(encoding="utf-8"))


def save_history(history_path: Path, history: dict[str, Any]) -> None:
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")


def is_duplicate(candidate: TopicCandidate, history: dict[str, Any], threshold: float = 0.72) -> bool:
    norm_new = normalize_title(candidate.title)
    for item in history.get("published", []):
        if item.get("topic_id") == candidate.topic_id:
            return True
        if candidate.source_url and item.get("source_url") == candidate.source_url:
            return True
        norm_old = normalize_title(item.get("title", ""))
        if norm_old and SequenceMatcher(None, norm_new, norm_old).ratio() >= threshold:
            return True
    return False


def fetch_article_text(url: str, timeout: int = 10) -> str:
    if not url:
        return ""
    try:
        resp = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": "CapCheckBot/1.0 (+https://github.com)"},
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "aside"]):
            tag.decompose()
        paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
        cleaned = "\n".join(p for p in paragraphs if len(p) > 40)
        return cleaned[:4500]
    except Exception:
        return ""


def score_candidate(title: str, summary: str, is_evergreen: bool) -> float:
    text = f"{title} {summary}".lower()
    high_signal_keywords = [
        "rate", "inflation", "credit", "emi", "tax", "etf", "index", "ipo",
        "sebi", "rbi", "fed", "yield", "bond", "debt", "mutual fund", "crypto",
        "gen z", "salary", "rent", "loan", "bank", "fintech", "upi", "fee",
    ]
    hits = sum(1 for kw in high_signal_keywords if kw in text)
    base = 5.0 if not is_evergreen else 4.0
    return base + min(hits * 1.2, 6.0)


def collect_candidates(config: dict[str, Any], history_path: Path) -> list[TopicCandidate]:
    history = load_history(history_path)
    candidates: list[TopicCandidate] = []

    for feed_cfg in config.get("rss_feeds", []):
        try:
            if feedparser is not None:
                entries = feedparser.parse(feed_cfg["url"]).entries[:6]
            else:
                xml_resp = requests.get(feed_cfg["url"], timeout=10)
                root_xml = ET.fromstring(xml_resp.text)
                entries = [
                    {
                        "title": (item.findtext("title") or ""),
                        "link": (item.findtext("link") or ""),
                        "summary": (item.findtext("description") or ""),
                    }
                    for item in root_xml.findall(".//item")[:6]
                ]
            for entry in entries:
                title = (entry.get("title") or "").strip()
                link = (entry.get("link") or "").strip()
                summary = BeautifulSoup(entry.get("summary") or "", "html.parser").get_text(" ", strip=True)
                if not title:
                    continue
                cand = TopicCandidate(
                    topic_id=make_topic_id(title, link),
                    title=title,
                    category=feed_cfg.get("category", "Market Lore"),
                    source_name=feed_cfg.get("name", "RSS Feed"),
                    source_url=link,
                    summary=summary[:600],
                    raw_context="",
                    is_evergreen=False,
                    score=score_candidate(title, summary, is_evergreen=False),
                )
                if not is_duplicate(cand, history):
                    candidates.append(cand)
        except Exception:
            continue

    for ev in config.get("evergreen_backlog", []):
        cand = TopicCandidate(
            topic_id=make_topic_id(ev["title"], "evergreen"),
            title=ev["title"],
            category=ev.get("category", "Money Moves"),
            source_name="CapCheck Evergreen Backlog",
            source_url="",
            summary=ev.get("angle", ""),
            raw_context=ev.get("angle", ""),
            is_evergreen=True,
            score=score_candidate(ev["title"], ev.get("angle", ""), is_evergreen=True),
        )
        if not is_duplicate(cand, history):
            candidates.append(cand)

    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates


def enrich_candidate(candidate: TopicCandidate) -> TopicCandidate:
    if not candidate.is_evergreen and candidate.source_url and not candidate.raw_context:
        candidate.raw_context = fetch_article_text(candidate.source_url) or candidate.summary
    return candidate


def record_published(history_path: Path, candidate: TopicCandidate, slug: str) -> None:
    history = load_history(history_path)
    history.setdefault("published", []).append(
        {
            "topic_id": candidate.topic_id,
            "title": candidate.title,
            "slug": slug,
            "source_url": candidate.source_url,
            "published_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    save_history(history_path, history)
