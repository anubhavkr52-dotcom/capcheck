"""Automated tests for CapCheck ingestion, QA gate, static site, and twice-daily social automation."""

from pathlib import Path
import yaml

from pipeline.build_site import build_all, parse_post
from pipeline.generate import qa_gate
from pipeline.ingest import TopicCandidate, is_duplicate
from pipeline.social import (
    build_social_assets_for_post,
    record_ig_published,
    select_next_ig_item,
)


def test_deduplication():
    history = {
        "published": [
            {
                "topic_id": "abc123",
                "title": "Why No-Cost EMI Is Quietly Costing You Money",
                "source_url": "https://example.com/emi",
            }
        ]
    }
    dup_url = TopicCandidate("xyz", "Different Title", "Credit & Debt", "Test", "https://example.com/emi", "", "")
    dup_title = TopicCandidate("xyz2", "Why No Cost EMI Is Quietly Costing You Money!", "Credit & Debt", "Test", "", "", "")
    fresh = TopicCandidate("xyz3", "Understanding Sovereign Gold Bonds vs ETFs", "Money Moves", "Test", "https://example.com/sgb", "", "")

    assert is_duplicate(dup_url, history) is True
    assert is_duplicate(dup_title, history) is True
    assert is_duplicate(fresh, history) is False


def test_qa_gate():
    short_article = {"body_markdown": "## TL;DR\nToo short."}
    ok, issues = qa_gate(short_article, min_word_count=100)
    assert ok is False
    assert len(issues) >= 2

    long_body = "## TL;DR\n" + ("word " * 150) + "\n| A | B |\n| --- | --- |\n| 1 | 2 |\n"
    ok2, issues2 = qa_gate({"body_markdown": long_body}, min_word_count=100)
    assert ok2 is True
    assert issues2 == []


def test_static_build(tmp_path: Path):
    root = Path(__file__).resolve().parent.parent
    config = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8"))
    posts_dir = root / "content" / "posts"
    dist_dir = tmp_path / "dist"
    preview_out = tmp_path / "preview.html"

    posts = build_all(root, config, posts_dir, dist_dir, preview_out=preview_out)
    assert len(posts) >= 3
    assert (dist_dir / "index.html").exists()
    assert (dist_dir / "rss.xml").exists()
    assert (dist_dir / "sitemap.xml").exists()
    assert preview_out.exists()
    for p in posts:
        assert (dist_dir / "posts" / f"{p['slug']}.html").exists()


def test_social_assets_generation(tmp_path: Path):
    root = Path(__file__).resolve().parent.parent
    config = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8"))
    md_file = sorted((root / "content" / "posts").glob("*.md"))[0]
    meta = parse_post(md_file)
    body_md = md_file.read_text(encoding="utf-8").split("---", 2)[-1]

    assets = build_social_assets_for_post(meta, body_md, config, tmp_path / "dist", fmt="both", use_gemini=False)
    assert len(assets["slide_paths"]) == 5
    for sp in assets["slide_paths"]:
        assert sp.exists() and sp.stat().st_size > 10000
    assert assets["reel_path"] is not None
    assert assets["reel_path"].exists() and assets["reel_path"].stat().st_size > 10000


def test_twice_daily_ig_selection(tmp_path: Path):
    root = Path(__file__).resolve().parent.parent
    config = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8"))
    posts_dir = root / "content" / "posts"
    ig_history = tmp_path / "instagram_history.json"

    k1, m1, _ = select_next_ig_item(config, posts_dir, ig_history, "carousel", allow_rss_fallback=False)
    record_ig_published(ig_history, k1, "carousel", m1["title"], "id1")

    # Same day evening Reel can still use the same post as a Reel, while next Carousel advances to post 2
    k1_reel, m1_reel, _ = select_next_ig_item(config, posts_dir, ig_history, "reel", allow_rss_fallback=False)
    assert k1_reel == k1
    record_ig_published(ig_history, k1_reel, "reel", m1_reel["title"], "id2")

    k2, _, _ = select_next_ig_item(config, posts_dir, ig_history, "carousel", allow_rss_fallback=False)
    assert k2 != k1
