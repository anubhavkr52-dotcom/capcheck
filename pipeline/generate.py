"""Multi-pass Gemini deep-dive article generator with automated QA gate."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pipeline.ingest import TopicCandidate


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:72].rstrip("-")


def build_generation_prompt(candidate: TopicCandidate, config: dict[str, Any]) -> str:
    sections = "\n".join(f"- {s}" for s in config["editorial_voice"]["required_sections"])
    min_words = config["site"].get("min_word_count", 1400)
    return f"""You are the lead editor of **{config['site']['name']}** ("{config['site']['tagline']}").
Write a deeply detailed, institutionally accurate, Gen-Z-friendly finance deep dive.

TOPIC: {candidate.title}
CATEGORY: {candidate.category}
SOURCE NAME: {candidate.source_name}
SOURCE URL: {candidate.source_url or 'Evergreen Deep Dive (use verified general financial math and cite official regulatory/educational links only if provided in context)'}
SOURCE CONTEXT:
{candidate.raw_context or candidate.summary}

STRICT EDITORIAL RULES:
1. Voice: {config['editorial_voice']['tone']}. Sharp hooks, relatable analogies (subscriptions, UPI/credit cards, first paycheck, rent, startup equity), zero boring textbook throat-clearing.
2. Depth: At least {min_words} words. Include concrete numerical examples, step-by-step math, and at least one Markdown comparison table.
3. Structure: Include these exact H2 (`##`) sections:
{sections}
4. Grounding: Never invent fake statistics, fake quotes, or fabricated URLs. Only cite `{candidate.source_url}` if present, or label illustrative calculations clearly as "Illustrative Example".
5. Output ONLY valid JSON with keys:
   - "title": punchy Gen-Z-friendly headline
   - "subtitle": 1-sentence hook
   - "tags": list of 3-5 lowercase tags
   - "tldr_bullets": list of 3 concise takeaway strings
   - "body_markdown": full article body in Markdown (starting with `## TL;DR (The 30-Second Receipt)` and ending with `## Receipts & Sources`)
"""


def qa_gate(article: dict[str, Any], min_word_count: int = 1200) -> tuple[bool, list[str]]:
    issues: list[str] = []
    body = article.get("body_markdown", "")
    words = len(body.split())
    if words < min_word_count:
        issues.append(f"Word count too low ({words} < {min_word_count}).")
    if "## " not in body:
        issues.append("Missing H2 section headers.")
    if "|" not in body or "---" not in body:
        issues.append("Missing Markdown comparison/data table.")
    for banned in ["[insert", "[tbd", "lorem ipsum", "as an ai"]:
        if banned in body.lower():
            issues.append(f"Contains banned placeholder or meta phrase: {banned}")
    return len(issues) == 0, issues


def generate_article(candidate: TopicCandidate, config: dict[str, Any], out_dir: Path) -> Path:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is required for live generation.")

    from google import genai  # lazy import so build/tests run without API key

    client = genai.Client(api_key=api_key)
    prompt = build_generation_prompt(candidate, config)

    response = client.models.generate_content(
        model=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
        contents=prompt,
        config={"response_mime_type": "application/json", "temperature": 0.7},
    )
    article = json.loads(response.text)

    passed, issues = qa_gate(article, min_word_count=config["site"].get("min_word_count", 1200))
    if not passed:
        repair_prompt = (
            f"The previous draft failed automated QA checks: {issues}.\n"
            f"Expand and fix the JSON draft below so it passes every check:\n\n{json.dumps(article)}"
        )
        repair_resp = client.models.generate_content(
            model=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
            contents=repair_prompt,
            config={"response_mime_type": "application/json", "temperature": 0.5},
        )
        article = json.loads(repair_resp.text)
        passed, issues = qa_gate(article, min_word_count=config["site"].get("min_word_count", 1200))
        if not passed:
            raise ValueError(f"Article failed QA gate after repair pass: {issues}")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    slug = slugify(article["title"])
    word_count = len(article["body_markdown"].split())
    read_mins = max(1, round(word_count / 210))

    frontmatter = {
        "title": article["title"],
        "subtitle": article["subtitle"],
        "slug": slug,
        "date": today,
        "category": candidate.category,
        "tags": article.get("tags", []),
        "read_time": f"{read_mins} min read",
        "word_count": word_count,
        "tldr": article.get("tldr_bullets", []),
        "source_url": candidate.source_url,
    }

    disclaimer = config["editorial_voice"]["disclaimer"]
    md_content = (
        "---\n"
        + "\n".join(f"{k}: {json.dumps(v)}" for k, v in frontmatter.items())
        + "\n---\n\n"
        + article["body_markdown"].strip()
        + f"\n\n> **Fine Print:** {disclaimer}\n"
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{today}-{slug}.md"
    target.write_text(md_content, encoding="utf-8")
    return target
