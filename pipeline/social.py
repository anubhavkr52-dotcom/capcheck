"""Instagram Carousel & Reels automation for CapCheck using Gemini + Pillow + FFmpeg + IG Graph API."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
import textwrap
import time
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFont

from pipeline.build_site import parse_post
from pipeline.generate import slugify
from pipeline.ingest import collect_candidates, enrich_candidate

GRAPH_API_BASE = "https://graph.facebook.com/v21.0"


def _find_font(bold: bool = False) -> str | None:
    candidates = (
        [
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            return path
    return None


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = _find_font(bold=bold)
    if path:
        return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def load_ig_history(ig_history_path: Path) -> dict[str, Any]:
    if not ig_history_path.exists():
        return {"published": []}
    return json.loads(ig_history_path.read_text(encoding="utf-8"))


def save_ig_history(ig_history_path: Path, history: dict[str, Any]) -> None:
    ig_history_path.parent.mkdir(parents=True, exist_ok=True)
    ig_history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")


def _already_posted_ig(history: dict[str, Any], key: str, fmt: str) -> bool:
    return any(
        item.get("key") == key and item.get("format") == fmt
        for item in history.get("published", [])
    )


def record_ig_published(ig_history_path: Path, key: str, fmt: str, title: str, ig_media_id: str = "") -> None:
    history = load_ig_history(ig_history_path)
    history.setdefault("published", []).append(
        {
            "key": key,
            "format": fmt,
            "title": title,
            "ig_media_id": ig_media_id,
            "published_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    save_ig_history(ig_history_path, history)


def select_next_ig_item(
    config: dict[str, Any],
    posts_dir: Path,
    ig_history_path: Path,
    fmt: str,
    allow_rss_fallback: bool = True,
) -> tuple[str, dict[str, Any], str]:
    """Pick the next unpublished blog post or fresh RSS news item for the given IG format ('carousel' or 'reel')."""
    ig_history = load_ig_history(ig_history_path)

    for md_file in sorted(posts_dir.glob("*.md"), reverse=True):
        meta = parse_post(md_file)
        slug = meta["slug"]
        if not _already_posted_ig(ig_history, slug, fmt):
            body_md = md_file.read_text(encoding="utf-8").split("---", 2)[-1]
            return slug, meta, body_md

    if allow_rss_fallback:
        candidates = collect_candidates(config, ig_history_path)
        for cand in candidates:
            if not _already_posted_ig(ig_history, cand.topic_id, fmt):
                cand = enrich_candidate(cand)
                meta = {
                    "title": cand.title,
                    "subtitle": cand.summary[:180],
                    "slug": f"news-{slugify(cand.title)}-{fmt}",
                    "category": cand.category,
                    "read_time": "60s News Flash",
                    "word_count": len((cand.raw_context or cand.summary).split()),
                    "tags": ["financenews", "genzmoney", "capcheck"],
                    "tldr": [cand.summary[:140] or cand.title],
                    "source_url": cand.source_url,
                }
                return cand.topic_id, meta, cand.raw_context or cand.summary

    raise RuntimeError(f"No unpublished blog posts or RSS news items available for Instagram {fmt}.")


def generate_social_package(post_meta: dict[str, Any], body_markdown: str, config: dict[str, Any]) -> dict[str, Any]:
    """Use Gemini to convert a blog post or news item into an Instagram Carousel + Reel script."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is required to generate social scripts with Gemini.")

    from google import genai

    client = genai.Client(api_key=api_key)
    prompt = f"""You are the social media producer for {config['site']['name']} ({config['site']['tagline']}).
Turn the finance topic below into an Instagram Carousel (6 slides) and a 35-second Instagram Reel script.

TITLE: {post_meta.get('title', '')}
CATEGORY: {post_meta.get('category', 'Finance')}
SOURCE CONTEXT:
{body_markdown[:7000]}

Return ONLY valid JSON with:
- "carousel_slides": list of 6 objects, each with:
  - "tag": short 1-3 word uppercase pill (e.g. "THE TRAP", "THE MATH", "PLAYBOOK")
  - "headline": punchy <= 10 words
  - "body": crisp 1-2 sentence explanation (<= 28 words)
  - "stat": optional short metric callout (e.g. "42% APR + 18% GST" or "")
- "reel_beats": list of 4 objects (totaling ~30-40s), each with:
  - "on_screen_title": 3-6 words bold hook
  - "spoken_line": 1-2 natural spoken sentences for Gen-Z voiceover
  - "caption_text": short on-screen subtitle (<= 14 words)
  - "duration_sec": integer between 6 and 12
- "caption": engaging Instagram caption with link-in-bio CTA, 5-7 relevant hashtags, and short educational disclaimer.
"""
    resp = client.models.generate_content(
        model=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
        contents=prompt,
        config={"response_mime_type": "application/json", "temperature": 0.7},
    )
    return json.loads(resp.text)


def build_fallback_social_package(post_meta: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """Deterministic fallback social package built from article frontmatter (for offline/dry tests)."""
    tldr = post_meta.get("tldr") or [
        post_meta.get("subtitle", "Real finance math without the corporate jargon."),
        "Check the numbers before you click accept.",
        "Read the full breakdown on CapCheck.",
    ]
    slides = [
        {
            "tag": post_meta.get("category", "FINANCE").upper(),
            "headline": post_meta.get("title", "Finance Deep Dive"),
            "body": post_meta.get("subtitle", ""),
            "stat": post_meta.get("read_time", "7 min read"),
        }
    ]
    for idx, point in enumerate(tldr[:3], start=1):
        slides.append(
            {
                "tag": f"RECEIPT #{idx}",
                "headline": f"Key Takeaway #{idx}",
                "body": point,
                "stat": "",
            }
        )
    slides.append(
        {
            "tag": "READ FULL GUIDE",
            "headline": "Get the Full Math & Playbook",
            "body": f"Read the complete breakdown on {config['site']['name']} (link in bio).",
            "stat": "NO CAP",
        }
    )

    beats = [
        {
            "on_screen_title": "Stop Falling For This",
            "spoken_line": post_meta.get("title", "Here is the finance math nobody tells you."),
            "caption_text": post_meta.get("subtitle", "")[:70],
            "duration_sec": 4,
        },
        {
            "on_screen_title": "The Real Math",
            "spoken_line": tldr[0],
            "caption_text": tldr[0][:75],
            "duration_sec": 5,
        },
        {
            "on_screen_title": "Save This Playbook",
            "spoken_line": f"Read the full deep dive on {config['site']['name']} via the link in bio.",
            "caption_text": f"Full breakdown on {config['site']['name']} (link in bio)",
            "duration_sec": 4,
        },
    ]

    tags = " ".join(f"#{str(t).replace('-', '')}" for t in post_meta.get("tags", ["personalfinance", "genzmoney"]))
    caption = (
        f"{post_meta.get('title', '')}\n\n"
        f"{post_meta.get('subtitle', '')}\n\n"
        f"Full deep dive + calculators in bio.\n\n"
        f"{config['editorial_voice']['disclaimer']}\n\n{tags}"
    )
    return {"carousel_slides": slides, "reel_beats": beats, "caption": caption}


def generate_tts_audio(spoken_script: str, out_wav: Path, voice_name: str = "Kore") -> Path:
    """Generate natural voiceover audio using Gemini TTS (gemini-3.8-flash-tts)."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is required for Gemini TTS.")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    tts_model = os.environ.get("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts")
    response = client.models.generate_content(
        model=tts_model,
        contents=spoken_script,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                )
            ),
        ),
    )
    part = response.candidates[0].content.parts[0]
    raw_audio = part.inline_data.data
    if isinstance(raw_audio, str):
        raw_audio = base64.b64decode(raw_audio)

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(raw_audio)
    return out_wav


def _draw_wrapped(
    draw: ImageDraw.ImageDraw,
    text: str,
    x: int,
    y: int,
    max_chars: int,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: str,
    line_spacing: int = 14,
) -> int:
    lines = textwrap.wrap(text.strip(), width=max_chars)
    curr_y = y
    for line in lines:
        draw.text((x, curr_y), line, font=font, fill=fill)
        bbox = draw.textbbox((x, curr_y), line, font=font)
        curr_y += (bbox[3] - bbox[1]) + line_spacing
    return curr_y


def render_carousel_images(slides: list[dict[str, Any]], post_meta: dict[str, Any], out_dir: Path) -> list[Path]:
    """Render 1080x1350 (4:5) Instagram Carousel PNGs with CapCheck dark/lime styling."""
    out_dir.mkdir(parents=True, exist_ok=True)
    bg = "#0b0d12"
    surface = "#131722"
    border = "#252c3f"
    accent = "#a3e635"
    accent2 = "#38bdf8"
    text_col = "#f3f5f9"
    muted = "#9aa4b8"

    font_tag = _load_font(28, bold=True)
    font_h1 = _load_font(58, bold=True)
    font_body = _load_font(38, bold=False)
    font_stat = _load_font(44, bold=True)
    font_footer = _load_font(26, bold=True)

    outputs: list[Path] = []
    total = len(slides)
    for idx, slide in enumerate(slides, start=1):
        img = Image.new("RGB", (1080, 1350), bg)
        draw = ImageDraw.Draw(img)

        draw.rounded_rectangle([48, 48, 1032, 1302], radius=32, fill=surface, outline=border, width=3)
        draw.rounded_rectangle([88, 96, 360, 148], radius=24, fill=accent)
        tag = (slide.get("tag") or post_meta.get("category", "FINANCE")).upper()[:22]
        draw.text((112, 106), tag, font=font_tag, fill="#091002")
        draw.text((900, 106), f"{idx:02d}/{total:02d}", font=font_tag, fill=muted)

        y = 220
        y = _draw_wrapped(draw, slide.get("headline", ""), 88, y, max_chars=24, font=font_h1, fill=text_col, line_spacing=18)
        y += 36
        y = _draw_wrapped(draw, slide.get("body", ""), 88, y, max_chars=38, font=font_body, fill=muted, line_spacing=16)

        stat = (slide.get("stat") or "").strip()
        if stat:
            box_top = max(y + 40, 880)
            draw.rounded_rectangle([88, box_top, 992, box_top + 130], radius=20, fill="#1a2030", outline=accent2, width=2)
            draw.text((120, box_top + 40), stat[:32], font=font_stat, fill=accent2)

        draw.line([88, 1190, 992, 1190], fill=border, width=2)
        draw.text((88, 1220), "CAPCHECK  •  FINANCE, NO CAP", font=font_footer, fill=accent)
        draw.text((810, 1220), "SWIPE →" if idx < total else "SAVE POST", font=font_footer, fill=text_col)

        out_path = out_dir / f"slide_{idx:02d}.png"
        img.save(out_path, format="PNG")
        outputs.append(out_path)
    return outputs


def render_reel_video(
    reel_beats: list[dict[str, Any]],
    post_meta: dict[str, Any],
    out_mp4: Path,
    audio_wav: Path | None = None,
) -> Path:
    """Assemble a 1080x1920 vertical Reel MP4 from beat cards + optional Gemini TTS audio via FFmpeg."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    font_tag = _load_font(34, bold=True)
    font_title = _load_font(68, bold=True)
    font_cap = _load_font(44, bold=False)
    font_brand = _load_font(30, bold=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        concat_lines: list[str] = []

        for idx, beat in enumerate(reel_beats, start=1):
            img = Image.new("RGB", (1080, 1920), "#0b0d12")
            draw = ImageDraw.Draw(img)
            draw.rounded_rectangle([54, 160, 1026, 1740], radius=36, fill="#131722", outline="#252c3f", width=3)
            draw.rounded_rectangle([96, 220, 440, 282], radius=28, fill="#a3e635")
            draw.text((124, 232), post_meta.get("category", "FINANCE").upper()[:18], font=font_tag, fill="#091002")

            y = 390
            y = _draw_wrapped(draw, beat.get("on_screen_title", ""), 96, y, max_chars=20, font=font_title, fill="#f3f5f9", line_spacing=20)
            y += 60
            draw.rounded_rectangle([96, y, 984, y + 320], radius=24, fill="#1a2030", outline="#38bdf8", width=2)
            _draw_wrapped(draw, beat.get("caption_text", ""), 130, y + 48, max_chars=30, font=font_cap, fill="#f3f5f9", line_spacing=16)

            draw.text((96, 1630), "CAPCHECK  •  FINANCE, NO CAP", font=font_brand, fill="#a3e635")

            frame_path = tmp_dir / f"beat_{idx:02d}.png"
            img.save(frame_path, format="PNG")
            dur = max(2, int(beat.get("duration_sec", 5)))
            concat_lines.append(f"file '{frame_path.as_posix()}'")
            concat_lines.append(f"duration {dur}")

        concat_lines.append(f"file '{(tmp_dir / f'beat_{len(reel_beats):02d}.png').as_posix()}'")
        concat_file = tmp_dir / "frames.txt"
        concat_file.write_text("\n".join(concat_lines), encoding="utf-8")

        cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file)]
        if audio_wav and audio_wav.exists():
            cmd += ["-i", str(audio_wav), "-c:a", "aac", "-b:a", "192k", "-shortest"]
        else:
            total_dur = sum(max(2, int(b.get("duration_sec", 5))) for b in reel_beats)
            cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100", "-t", str(total_dur), "-c:a", "aac"]

        cmd += [
            "-vf", "fps=30,format=yuv420p",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-movflags", "+faststart",
            str(out_mp4),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return out_mp4


def _wait_for_container(container_id: str, access_token: str, timeout_sec: int = 120) -> None:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        resp = requests.get(
            f"{GRAPH_API_BASE}/{container_id}",
            params={"fields": "status_code", "access_token": access_token},
            timeout=15,
        )
        resp.raise_for_status()
        status = resp.json().get("status_code")
        if status == "FINISHED":
            return
        if status == "ERROR":
            raise RuntimeError(f"Instagram media container {container_id} failed processing: {resp.text}")
        time.sleep(5)
    raise TimeoutError(f"Timed out waiting for Instagram container {container_id}")


def publish_instagram_carousel(ig_user_id: str, access_token: str, image_urls: list[str], caption: str) -> str:
    """Publish a multi-image Carousel to Instagram via the Meta Graph API."""
    child_ids: list[str] = []
    for url in image_urls[:10]:
        r = requests.post(
            f"{GRAPH_API_BASE}/{ig_user_id}/media",
            data={"image_url": url, "is_carousel_item": "true", "access_token": access_token},
            timeout=20,
        )
        r.raise_for_status()
        child_ids.append(r.json()["id"])

    parent = requests.post(
        f"{GRAPH_API_BASE}/{ig_user_id}/media",
        data={
            "media_type": "CAROUSEL",
            "children": ",".join(child_ids),
            "caption": caption[:2200],
            "access_token": access_token,
        },
        timeout=20,
    )
    parent.raise_for_status()
    parent_id = parent.json()["id"]
    _wait_for_container(parent_id, access_token)

    pub = requests.post(
        f"{GRAPH_API_BASE}/{ig_user_id}/media_publish",
        data={"creation_id": parent_id, "access_token": access_token},
        timeout=20,
    )
    pub.raise_for_status()
    return pub.json()["id"]


def publish_instagram_reel(ig_user_id: str, access_token: str, video_url: str, caption: str) -> str:
    """Publish a 9:16 Reel MP4 to Instagram via the Meta Graph API."""
    r = requests.post(
        f"{GRAPH_API_BASE}/{ig_user_id}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption[:2200],
            "share_to_feed": "true",
            "access_token": access_token,
        },
        timeout=20,
    )
    r.raise_for_status()
    container_id = r.json()["id"]
    _wait_for_container(container_id, access_token, timeout_sec=180)

    pub = requests.post(
        f"{GRAPH_API_BASE}/{ig_user_id}/media_publish",
        data={"creation_id": container_id, "access_token": access_token},
        timeout=20,
    )
    pub.raise_for_status()
    return pub.json()["id"]


def build_social_assets_for_post(
    post_meta: dict[str, Any],
    body_markdown: str,
    config: dict[str, Any],
    dist_dir: Path,
    fmt: str = "both",
    use_gemini: bool = True,
) -> dict[str, Any]:
    """Generate social script and requested format ('carousel', 'reel', or 'both') under dist/social/<slug>/."""
    slug = post_meta["slug"]
    social_dir = dist_dir / "social" / slug
    social_dir.mkdir(parents=True, exist_ok=True)

    pkg_path = social_dir / "social_package.json"
    if pkg_path.exists():
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    elif use_gemini and os.environ.get("GEMINI_API_KEY"):
        pkg = generate_social_package(post_meta, body_markdown, config)
        pkg_path.write_text(json.dumps(pkg, indent=2), encoding="utf-8")
    else:
        pkg = build_fallback_social_package(post_meta, config)
        pkg_path.write_text(json.dumps(pkg, indent=2), encoding="utf-8")

    slide_paths: list[Path] = []
    reel_path: Path | None = None
    if fmt in ("carousel", "both"):
        slide_paths = render_carousel_images(pkg["carousel_slides"], post_meta, social_dir)

    if fmt in ("reel", "both"):
        audio_wav: Path | None = None
        if use_gemini and os.environ.get("GEMINI_API_KEY"):
            spoken = " ".join(b.get("spoken_line", "") for b in pkg["reel_beats"])
            audio_wav = generate_tts_audio(spoken, social_dir / "voiceover.wav")
        reel_path = render_reel_video(pkg["reel_beats"], post_meta, social_dir / "reel.mp4", audio_wav=audio_wav)

    base_url = config["site"]["base_url"].rstrip("/")
    return {
        "slug": slug,
        "title": post_meta.get("title", ""),
        "caption": pkg["caption"],
        "slide_paths": slide_paths,
        "reel_path": reel_path,
        "slide_urls": [f"{base_url}/social/{slug}/{p.name}" for p in slide_paths],
        "reel_url": f"{base_url}/social/{slug}/{reel_path.name}" if reel_path else "",
    }
