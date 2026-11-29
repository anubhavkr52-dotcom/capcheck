"""Zero-intervention orchestrator for CapCheck:
- Blog cadence: 3 posts/week (Mon/Wed/Fri)
- Instagram cadence: 2 posts/day (Morning Carousel + Evening Reel)
"""

from __future__ import annotations

import argparse
import os
from datetime import datetime, timezone
from pathlib import Path

import yaml

from pipeline.build_site import build_all
from pipeline.generate import generate_article, slugify
from pipeline.ingest import collect_candidates, enrich_candidate, record_published
from pipeline.social import (
    build_social_assets_for_post,
    publish_instagram_carousel,
    publish_instagram_reel,
    record_ig_published,
    select_next_ig_item,
)


def resolve_ig_format(arg_format: str, config: dict) -> str:
    if arg_format in ("carousel", "reel"):
        return arg_format
    utc_hour = datetime.now(timezone.utc).hour
    ig_cfg = config.get("instagram", {})
    return ig_cfg.get("morning_format", "carousel") if utc_hour < 12 else ig_cfg.get("evening_format", "reel")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run CapCheck automated finance blog & Instagram pipeline.")
    parser.add_argument("--build-only", action="store_true", help="Skip blog LLM generation and rebuild site from existing posts.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and score top topic candidate without generating.")
    parser.add_argument("--social", action="store_true", help="Also generate Instagram Carousel/Reel assets.")
    parser.add_argument("--social-only", action="store_true", help="Skip blog post generation and run only the daily Instagram slot.")
    parser.add_argument("--ig-format", choices=["auto", "carousel", "reel", "both"], default="auto", help="Instagram format for this run.")
    parser.add_argument("--publish-ig", action="store_true", help="Publish generated social assets to Instagram Graph API.")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    config = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8"))
    history_path = root / "data" / "published_history.json"
    ig_history_path = root / "data" / "instagram_history.json"
    posts_dir = root / "content" / "posts"
    dist_dir = root / "dist"

    if not args.build_only and not args.social_only:
        candidates = collect_candidates(config, history_path)
        if not candidates:
            print("No new unique blog topics found. Rebuilding static site only.")
        else:
            count = config["site"].get("posts_per_run", 1)
            for cand in candidates[:count]:
                cand = enrich_candidate(cand)
                print(f"Selected blog topic [{cand.score:.1f}]: {cand.title} ({cand.category})")
                if args.dry_run:
                    continue
                post_path = generate_article(cand, config, posts_dir)
                record_published(history_path, cand, slugify(cand.title))
                print(f"Generated and QA-passed blog post: {post_path.name}")

    if not args.dry_run:
        build_all(root, config, posts_dir, dist_dir)
        print(f"Static site built cleanly in {dist_dir}")

        if args.social or args.social_only:
            fmt = resolve_ig_format(args.ig_format, config) if args.ig_format != "both" else "both"
            formats_to_run = ["carousel", "reel"] if fmt == "both" else [fmt]

            for target_fmt in formats_to_run:
                item_key, meta, body_md = select_next_ig_item(config, posts_dir, ig_history_path, target_fmt)
                assets = build_social_assets_for_post(meta, body_md, config, dist_dir, fmt=target_fmt)
                print(f"Prepared IG {target_fmt} for '{meta['title']}' in {dist_dir / 'social' / assets['slug']}")

                if args.publish_ig:
                    ig_id = os.environ.get("IG_USER_ID")
                    ig_token = os.environ.get("IG_ACCESS_TOKEN")
                    if not ig_id or not ig_token:
                        raise RuntimeError("IG_USER_ID and IG_ACCESS_TOKEN are required for --publish-ig.")
                    if target_fmt == "carousel":
                        media_id = publish_instagram_carousel(ig_id, ig_token, assets["slide_urls"], assets["caption"])
                    else:
                        media_id = publish_instagram_reel(ig_id, ig_token, assets["reel_url"], assets["caption"])
                    record_ig_published(ig_history_path, item_key, target_fmt, meta["title"], media_id)
                    print(f"Published IG {target_fmt} (media_id={media_id})")


if __name__ == "__main__":
    main()
