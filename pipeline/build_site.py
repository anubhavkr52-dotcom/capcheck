"""Static site generator + single-file interactive preview builder for CapCheck."""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import markdown


def parse_post(md_path: Path) -> dict[str, Any]:
    raw = md_path.read_text(encoding="utf-8")
    if not raw.startswith("---"):
        raise ValueError(f"Missing YAML/JSON frontmatter in {md_path}")
    _, fm_block, body = raw.split("---", 2)
    meta: dict[str, Any] = {}
    for line in fm_block.strip().splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key = key.strip()
        val = val.strip()
        try:
            meta[key] = json.loads(val)
        except Exception:
            meta[key] = val.strip('"').strip("'")

    md_converter = markdown.Markdown(extensions=["tables", "fenced_code", "toc"])
    body_html = md_converter.convert(body.strip())
    meta["body_html"] = body_html
    meta["filename"] = md_path.name
    meta.setdefault("slug", md_path.stem)
    meta.setdefault("tags", [])
    meta.setdefault("tldr", [])
    meta.setdefault("read_time", "7 min read")
    return meta


COMMON_CSS = """
:root {
  --bg: #0b0d12;
  --surface: #131722;
  --surface-2: #1a2030;
  --text: #f3f5f9;
  --muted: #9aa4b8;
  --accent: #a3e635;
  --accent-2: #38bdf8;
  --border: #252c3f;
  --danger: #fb7185;
}
[data-theme="light"] {
  --bg: #f8fafc;
  --surface: #ffffff;
  --surface-2: #f1f5f9;
  --text: #0f172a;
  --muted: #475569;
  --accent: #16a34a;
  --accent-2: #0284c7;
  --border: #e2e8f0;
  --danger: #e11d48;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: 'Inter', system-ui, -apple-system, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.65;
  transition: background 0.2s, color 0.2s;
}
.container { max-width: 1080px; margin: 0 auto; padding: 0 20px; }
header {
  position: sticky; top: 0; z-index: 40;
  background: rgba(11, 13, 18, 0.85);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--border);
}
[data-theme="light"] header { background: rgba(248, 250, 252, 0.9); }
.nav-inner {
  display: flex; align-items: center; justify-content: space-between;
  gap: 12px; padding: 14px 0; flex-wrap: wrap;
}
.brand {
  display: flex; align-items: center; gap: 10px;
  font-weight: 800; font-size: 1.25rem; letter-spacing: -0.03em;
  color: var(--text); text-decoration: none; cursor: pointer;
}
.brand-badge {
  background: var(--accent); color: #091002;
  padding: 2px 8px; border-radius: 6px; font-size: 0.72rem; font-weight: 800;
  text-transform: uppercase; letter-spacing: 0.05em;
}
.btn {
  background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
  padding: 7px 13px; border-radius: 8px; font-size: 0.85rem; font-weight: 600;
  cursor: pointer; transition: 0.15s; text-decoration: none; display: inline-flex; align-items: center; gap: 6px;
}
.btn:hover { border-color: var(--accent); }
.btn-accent { background: var(--accent); color: #091002; border-color: var(--accent); }
.hero {
  padding: 44px 0 28px;
  border-bottom: 1px solid var(--border);
}
.hero h1 { font-size: clamp(2rem, 4vw, 3rem); line-height: 1.1; margin: 0 0 12px; letter-spacing: -0.04em; }
.hero p { color: var(--muted); font-size: 1.05rem; max-width: 680px; margin: 0; }
.pill-row { display: flex; gap: 8px; flex-wrap: wrap; margin: 22px 0; }
.pill {
  background: var(--surface); border: 1px solid var(--border); color: var(--muted);
  padding: 6px 14px; border-radius: 999px; font-size: 0.83rem; font-weight: 600; cursor: pointer;
}
.pill.active, .pill:hover { background: var(--accent); color: #091002; border-color: var(--accent); }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(310px, 1fr)); gap: 18px; margin: 24px 0 48px; }
.card {
  background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
  padding: 22px; display: flex; flex-direction: column; justify-content: space-between;
  transition: transform 0.15s, border-color 0.15s; cursor: pointer;
}
.card:hover { transform: translateY(-2px); border-color: var(--accent); }
.meta { font-size: 0.78rem; color: var(--muted); display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.cat-tag { color: var(--accent); font-weight: 700; text-transform: uppercase; font-size: 0.72rem; letter-spacing: 0.06em; }
.card h2 { font-size: 1.22rem; line-height: 1.3; margin: 10px 0 8px; letter-spacing: -0.02em; }
.card p { color: var(--muted); font-size: 0.92rem; margin: 0 0 14px; }
.tldr-box {
  background: var(--surface-2); border-left: 3px solid var(--accent);
  padding: 16px 18px; border-radius: 0 10px 10px 0; margin: 20px 0;
}
.article-body { max-width: 780px; margin: 28px auto 60px; }
.article-body h1 { font-size: clamp(1.8rem, 3.5vw, 2.5rem); line-height: 1.15; letter-spacing: -0.03em; margin-bottom: 10px; }
.article-body h2 { margin-top: 34px; font-size: 1.4rem; letter-spacing: -0.02em; border-bottom: 1px solid var(--border); padding-bottom: 6px; }
.article-body h3 { margin-top: 24px; font-size: 1.12rem; color: var(--accent-2); }
.article-body table { width: 100%; border-collapse: collapse; margin: 20px 0; font-size: 0.9rem; overflow-x: auto; display: block; }
.article-body th, .article-body td { border: 1px solid var(--border); padding: 10px 12px; text-align: left; }
.article-body th { background: var(--surface-2); font-weight: 700; }
.article-body blockquote {
  margin: 20px 0; padding: 12px 16px; background: var(--surface-2);
  border-left: 3px solid var(--accent-2); border-radius: 0 8px 8px 0; color: var(--muted);
}
.article-body a { color: var(--accent-2); }
.progress-bar { position: fixed; top: 0; left: 0; height: 3px; background: var(--accent); width: 0%; z-index: 60; }
.calc-panel {
  background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
  padding: 22px; margin: 24px 0 40px;
}
.calc-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; margin-top: 14px; }
.field label { display: block; font-size: 0.8rem; color: var(--muted); margin-bottom: 4px; font-weight: 600; }
.field input {
  width: 100%; padding: 9px 11px; border-radius: 8px; border: 1px solid var(--border);
  background: var(--surface-2); color: var(--text); font-size: 0.95rem;
}
.stat-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-top: 16px; }
.stat { background: var(--surface-2); padding: 14px; border-radius: 10px; border: 1px solid var(--border); }
.stat .k { font-size: 0.76rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }
.stat .v { font-size: 1.35rem; font-weight: 800; color: var(--accent); margin-top: 2px; }
footer { border-top: 1px solid var(--border); padding: 28px 0; color: var(--muted); font-size: 0.85rem; text-align: center; }
"""


def render_static_post_page(post: dict[str, Any], config: dict[str, Any]) -> str:
    site = config["site"]
    tags_html = " ".join(f"<span class='pill'>#{html.escape(str(t))}</span>" for t in post["tags"])
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(post['title'])} — {html.escape(site['name'])}</title>
  <meta name="description" content="{html.escape(post.get('subtitle', ''))}" />
  <style>{COMMON_CSS}</style>
</head>
<body>
  <div class="progress-bar" id="progressBar"></div>
  <header>
    <div class="container nav-inner">
      <a class="brand" href="../index.html">{html.escape(site['name'])} <span class="brand-badge">No Cap</span></a>
      <button class="btn" id="themeBtn">Toggle Theme</button>
    </div>
  </header>
  <main class="container article-body">
    <a class="btn" href="../index.html">← All Deep Dives</a>
    <div class="meta" style="margin-top:18px">
      <span class="cat-tag">{html.escape(str(post.get('category', 'Finance')))}</span>
      <span>• {html.escape(str(post.get('date', '')))}</span>
      <span>• {html.escape(str(post.get('read_time', '')))}</span>
    </div>
    <h1>{html.escape(post['title'])}</h1>
    <p style="color:var(--muted);font-size:1.1rem">{html.escape(post.get('subtitle', ''))}</p>
    <div class="pill-row">{tags_html}</div>
    {post['body_html']}
  </main>
  <footer>{html.escape(site['name'])} • Automated Editorial Engine • {html.escape(config['editorial_voice']['disclaimer'])}</footer>
  <script>
    const btn = document.getElementById('themeBtn');
    btn.addEventListener('click', () => {{
      const next = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
      document.documentElement.setAttribute('data-theme', next);
    }});
    window.addEventListener('scroll', () => {{
      const h = document.documentElement;
      const pct = (h.scrollTop / (h.scrollHeight - h.clientHeight || 1)) * 100;
      document.getElementById('progressBar').style.width = pct + '%';
    }});
  </script>
</body>
</html>"""


def render_static_index(posts: list[dict[str, Any]], config: dict[str, Any]) -> str:
    site = config["site"]
    cards = []
    for p in posts:
        cards.append(
            f"""<article class="card" onclick="window.location='posts/{html.escape(p['slug'])}.html'">
              <div>
                <div class="meta">
                  <span class="cat-tag">{html.escape(str(p.get('category', 'Finance')))}</span>
                  <span>• {html.escape(str(p.get('date', '')))}</span>
                  <span>• {html.escape(str(p.get('read_time', '')))}</span>
                </div>
                <h2>{html.escape(p['title'])}</h2>
                <p>{html.escape(p.get('subtitle', ''))}</p>
              </div>
              <span style="color:var(--accent);font-weight:700;font-size:0.86rem">Read deep dive →</span>
            </article>"""
        )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(site['name'])} — {html.escape(site['tagline'])}</title>
  <link rel="alternate" type="application/rss+xml" title="{html.escape(site['name'])}" href="rss.xml" />
  <style>{COMMON_CSS}</style>
</head>
<body>
  <header>
    <div class="container nav-inner">
      <a class="brand" href="index.html">{html.escape(site['name'])} <span class="brand-badge">Autopilot</span></a>
      <a class="btn" href="rss.xml">RSS Feed</a>
    </div>
  </header>
  <section class="hero">
    <div class="container">
      <h1>{html.escape(site['tagline'])}</h1>
      <p>Zero-fluff, institutionally accurate financial deep dives built automatically for Gen Z.</p>
    </div>
  </section>
  <main class="container">
    <div class="grid">{"".join(cards)}</div>
  </main>
  <footer>{html.escape(site['name'])} • Powered by Automated GitHub Actions + Gemini Pipeline</footer>
</body>
</html>"""


def render_single_file_preview(posts: list[dict[str, Any]], config: dict[str, Any]) -> str:
    """Builds a self-contained single-file interactive HTML blog preview for Canvas."""
    site = config["site"]
    posts_json = json.dumps(
        [
            {
                "slug": p["slug"],
                "title": p["title"],
                "subtitle": p.get("subtitle", ""),
                "date": p.get("date", ""),
                "category": p.get("category", "Finance"),
                "read_time": p.get("read_time", "7 min read"),
                "word_count": p.get("word_count", 1500),
                "tags": p.get("tags", []),
                "tldr": p.get("tldr", []),
                "body_html": p["body_html"],
            }
            for p in posts
        ]
    )
    categories_json = json.dumps(["All"] + config.get("categories", []))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(site['name'])} — Automated Gen-Z Finance Blog</title>
  <style>{COMMON_CSS}</style>
</head>
<body>
  <div class="progress-bar" id="progressBar"></div>
  <header>
    <div class="container nav-inner">
      <div class="brand" id="homeLogo">{html.escape(site['name'])} <span class="brand-badge">No Cap • Autopilot</span></div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
        <button class="btn" id="calcToggleBtn">Side-Quest Math Calc</button>
        <button class="btn" id="themeBtn">Light / Dark</button>
      </div>
    </div>
  </header>

  <main class="container" id="appRoot"></main>

  <footer>
    <div class="container">
      {html.escape(site['name'])} • Zero-Intervention Automated Blog • {html.escape(config['editorial_voice']['disclaimer'])}
    </div>
  </footer>

  <script>
    const POSTS = {posts_json};
    const CATEGORIES = {categories_json};
    const state = {{
      activeCategory: "All",
      searchQuery: "",
      activeSlug: null,
      showCalc: false,
      sipMonthly: 10000,
      sipYears: 20,
      sipRate: 12,
      ccBalance: 50000,
      ccApr: 42
    }};

    function formatINR(n) {{
      return "₹" + Math.round(n).toLocaleString("en-IN");
    }}

    function computeSIP(monthly, years, annualPct) {{
      const r = annualPct / 12 / 100;
      const n = years * 12;
      if (r === 0) return monthly * n;
      return monthly * ((Math.pow(1 + r, n) - 1) / r) * (1 + r);
    }}

    function renderCalc() {{
      const sipTotal = computeSIP(state.sipMonthly, state.sipYears, state.sipRate);
      const invested = state.sipMonthly * state.sipYears * 12;
      const monthlyInterest = state.ccBalance * (state.ccApr / 12 / 100) * 1.18;
      return `
        <section class="calc-panel">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
            <div>
              <span class="cat-tag">Interactive Tool</span>
              <h2 style="margin:4px 0 0">SIP Compounding vs. Credit Card APR Reality Check</h2>
            </div>
            <button class="btn" id="closeCalcBtn">Hide Calculator</button>
          </div>
          <div class="calc-grid">
            <div class="field"><label>Monthly SIP (₹)</label><input id="inpSip" type="number" min="500" step="500" value="${{state.sipMonthly}}"></div>
            <div class="field"><label>Years</label><input id="inpYears" type="number" min="1" max="45" value="${{state.sipYears}}"></div>
            <div class="field"><label>Expected Return (% p.a.)</label><input id="inpRate" type="number" min="1" max="30" step="0.5" value="${{state.sipRate}}"></div>
            <div class="field"><label>Revolving Card Balance (₹)</label><input id="inpCc" type="number" min="1000" step="1000" value="${{state.ccBalance}}"></div>
          </div>
          <div class="stat-row">
            <div class="stat"><div class="k">Total Invested</div><div class="v" style="color:var(--text)">${{formatINR(invested)}}</div></div>
            <div class="stat"><div class="k">Projected SIP Corpus</div><div class="v">${{formatINR(sipTotal)}}</div></div>
            <div class="stat"><div class="k">Wealth Gained</div><div class="v" style="color:var(--accent-2)">${{formatINR(sipTotal - invested)}}</div></div>
            <div class="stat"><div class="k">Monthly Card Interest + 18% GST</div><div class="v" style="color:var(--danger)">${{formatINR(monthlyInterest)}}/mo</div></div>
          </div>
        </section>
      `;
    }}

    function render() {{
      const root = document.getElementById("appRoot");
      if (state.activeSlug) {{
        const post = POSTS.find(p => p.slug === state.activeSlug) || POSTS[0];
        const tldrItems = (post.tldr || []).map(item => `<li>${{item}}</li>`).join("");
        root.innerHTML = `
          ${{state.showCalc ? renderCalc() : ""}}
          <div class="article-body">
            <button class="btn" id="backBtn">← Back to all deep dives</button>
            <div class="meta" style="margin-top:18px">
              <span class="cat-tag">${{post.category}}</span>
              <span>• ${{post.date}}</span>
              <span>• ${{post.read_time}}</span>
              <span>• ${{post.word_count}} words</span>
            </div>
            <h1>${{post.title}}</h1>
            <p style="color:var(--muted);font-size:1.08rem">${{post.subtitle}}</p>
            ${{tldrItems ? `<div class="tldr-box"><strong>30-Second Receipt:</strong><ul style="margin:8px 0 0;padding-left:18px">${{tldrItems}}</ul></div>` : ""}}
            ${{post.body_html}}
          </div>
        `;
        document.getElementById("backBtn").addEventListener("click", () => {{
          state.activeSlug = null;
          window.scrollTo(0, 0);
          render();
        }});
      }} else {{
        const filtered = POSTS.filter(p => {{
          const catOk = state.activeCategory === "All" || p.category === state.activeCategory;
          const q = state.searchQuery.trim().toLowerCase();
          const qOk = !q || p.title.toLowerCase().includes(q) || p.subtitle.toLowerCase().includes(q) || p.category.toLowerCase().includes(q);
          return catOk && qOk;
        }});
        const pills = CATEGORIES.map(c =>
          `<button class="pill ${{state.activeCategory === c ? "active" : ""}}" data-cat="${{c}}">${{c}}</button>`
        ).join("");
        const cards = filtered.map(p => `
          <article class="card" data-slug="${{p.slug}}">
            <div>
              <div class="meta">
                <span class="cat-tag">${{p.category}}</span>
                <span>• ${{p.date}}</span>
                <span>• ${{p.read_time}}</span>
              </div>
              <h2>${{p.title}}</h2>
              <p>${{p.subtitle}}</p>
            </div>
            <span style="color:var(--accent);font-weight:700;font-size:0.86rem">Read full ${{p.word_count}}-word deep dive →</span>
          </article>
        `).join("") || `<p style="color:var(--muted)">No articles match that filter yet.</p>`;

        root.innerHTML = `
          <section class="hero">
            <h1>{html.escape(site['tagline'])}</h1>
            <p>Self-sustaining, zero-intervention financial deep dives. Real math, primary receipts, and zero corporate jargon.</p>
            <div style="margin-top:18px;max-width:420px">
              <div class="field"><input id="searchInput" type="search" placeholder="Search EMI traps, SIP math, rate cuts..." value="${{state.searchQuery}}"></div>
            </div>
            <div class="pill-row">${{pills}}</div>
          </section>
          ${{state.showCalc ? renderCalc() : ""}}
          <section class="grid">${{cards}}</section>
        `;

        document.querySelectorAll(".pill[data-cat]").forEach(el => {{
          el.addEventListener("click", () => {{
            state.activeCategory = el.getAttribute("data-cat");
            render();
          }});
        }});
        document.querySelectorAll(".card[data-slug]").forEach(el => {{
          el.addEventListener("click", () => {{
            state.activeSlug = el.getAttribute("data-slug");
            window.scrollTo(0, 0);
            render();
          }});
        }});
        const searchEl = document.getElementById("searchInput");
        searchEl.addEventListener("input", (e) => {{
          state.searchQuery = e.target.value;
          const pos = e.target.selectionStart;
          render();
          const newInput = document.getElementById("searchInput");
          newInput.focus();
          newInput.setSelectionRange(pos, pos);
        }});
      }}

      if (state.showCalc) {{
        document.getElementById("closeCalcBtn").addEventListener("click", () => {{ state.showCalc = false; render(); }});
        ["inpSip", "inpYears", "inpRate", "inpCc"].forEach(id => {{
          document.getElementById(id).addEventListener("input", (e) => {{
            const val = parseFloat(e.target.value) || 0;
            if (id === "inpSip") state.sipMonthly = val;
            if (id === "inpYears") state.sipYears = val;
            if (id === "inpRate") state.sipRate = val;
            if (id === "inpCc") state.ccBalance = val;
            render();
          }});
        }});
      }}
    }}

    document.getElementById("homeLogo").addEventListener("click", () => {{ state.activeSlug = null; render(); }});
    document.getElementById("calcToggleBtn").addEventListener("click", () => {{ state.showCalc = !state.showCalc; render(); }});
    document.getElementById("themeBtn").addEventListener("click", () => {{
      const next = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
      document.documentElement.setAttribute("data-theme", next);
    }});
    window.addEventListener("scroll", () => {{
      const h = document.documentElement;
      const pct = (h.scrollTop / (h.scrollHeight - h.clientHeight || 1)) * 100;
      document.getElementById("progressBar").style.width = pct + "%";
    }});

    render();
  </script>
</body>
</html>"""


def write_rss_and_sitemap(posts: list[dict[str, Any]], config: dict[str, Any], dist_dir: Path) -> None:
    base_url = config["site"]["base_url"].rstrip("/")
    items_xml = []
    urls_xml = [f"<url><loc>{xml_escape(base_url)}/</loc></url>"]

    for p in posts:
        post_url = f"{base_url}/posts/{p['slug']}.html"
        items_xml.append(
            f"<item><title>{xml_escape(p['title'])}</title>"
            f"<link>{xml_escape(post_url)}</link>"
            f"<description>{xml_escape(p.get('subtitle', ''))}</description>"
            f"<pubDate>{xml_escape(str(p.get('date', '')))}</pubDate></item>"
        )
        urls_xml.append(f"<url><loc>{xml_escape(post_url)}</loc></url>")

    rss = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0"><channel>'
        f"<title>{xml_escape(config['site']['name'])}</title>"
        f"<link>{xml_escape(base_url)}</link>"
        f"<description>{xml_escape(config['site']['tagline'])}</description>"
        + "".join(items_xml)
        + "</channel></rss>"
    )
    sitemap = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(urls_xml)
        + "</urlset>"
    )
    (dist_dir / "rss.xml").write_text(rss, encoding="utf-8")
    (dist_dir / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    (dist_dir / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base_url}/sitemap.xml\n", encoding="utf-8")


def build_all(root: Path, config: dict[str, Any], posts_dir: Path, dist_dir: Path, preview_out: Path | None = None) -> list[dict[str, Any]]:
    posts = [parse_post(p) for p in sorted(posts_dir.glob("*.md"), reverse=True)]
    dist_dir.mkdir(parents=True, exist_ok=True)
    (dist_dir / "posts").mkdir(parents=True, exist_ok=True)

    for post in posts:
        (dist_dir / "posts" / f"{post['slug']}.html").write_text(
            render_static_post_page(post, config), encoding="utf-8"
        )
    (dist_dir / "index.html").write_text(render_static_index(posts, config), encoding="utf-8")
    write_rss_and_sitemap(posts, config, dist_dir)

    if preview_out is not None:
        preview_out.parent.mkdir(parents=True, exist_ok=True)
        preview_out.write_text(render_single_file_preview(posts, config), encoding="utf-8")

    return posts
