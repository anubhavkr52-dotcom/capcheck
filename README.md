# CapCheck — Self-Sustaining Gen-Z Finance Blog & Instagram Autopilot

**CapCheck** (*"Finance, No Cap."*) is a zero-intervention, automated financial deep-dive blog and Instagram content engine. It ingests regulatory and market RSS feeds (SEBI, MarketWatch, Yahoo Finance) plus an evergreen personal-finance backlog, deduplicates topics, drafts 1,400–2,500 word Gen-Z-friendly breakdowns via Gemini, runs an automated QA/fact-check gate, renders **1080×1350 Instagram Carousel PNGs** and **1080×1920 Reels MP4s** (with Gemini TTS voiceover), deploys to GitHub Pages, and publishes to Instagram via the Meta Graph API.

## 3-Minute Zero-Intervention Setup

1. **Push this folder to a GitHub repository.**
2. **Update `site.base_url` in `config.yaml`** to your GitHub Pages URL (`https://<username>.github.io/<repo>`).
3. **Add your GitHub Secrets** (`Settings → Secrets and variables → Actions → New repository secret`):
   - `GEMINI_API_KEY` (required for blog + social script + TTS generation)
   - `IG_USER_ID` and `IG_ACCESS_TOKEN` (optional — add when ready to auto-publish Carousels & Reels to your Instagram Professional account)
4. **Enable GitHub Pages:** Go to `Settings → Pages → Source` and select **GitHub Actions**.
5. **Enable Write Permissions:** Go to `Settings → Actions → General → Workflow permissions` and select **Read and write permissions**.
6. **Done:** `.github/workflows/autopilot.yml` runs automatically every Monday, Wednesday, and Friday at 08:00 IST (02:30 UTC), or whenever you click **Run workflow**.

## Local Usage

```bash
pip install -r requirements.txt

# Rebuild static site from existing Markdown posts (no API key needed)
python -m pipeline.run_autopilot --build-only

# Build static site + offline sample Instagram Carousel PNGs & Reel MP4
python -m pipeline.run_autopilot --build-only --social

# Preview top scored topic candidate without generating
python -m pipeline.run_autopilot --dry-run

# Run full generation + social assets + build
export GEMINI_API_KEY="your-key"
python -m pipeline.run_autopilot --social

# Run automated tests
pytest
```
