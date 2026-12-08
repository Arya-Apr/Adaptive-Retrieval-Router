"""Record the README walkthrough GIF (docs/demo.gif) by driving the real web app in a real browser.

  pip install -e ".[demo]"                      # playwright + pillow (not needed to run Atlas)
  # start the API (:8000) and the web app (:3000) first, with Ollama running, then:
  python scripts/make_demo.py                   # uses Microsoft Edge or Chrome already installed; --browser chromium after `playwright install chromium`

It is an automated walkthrough, not a live screen capture: the questions are typed by a script, and the seconds spent waiting for the model are
cut to a few frames with a "model working" caption so the GIF is short. Answers are cached by question text: if you re-record, reword the three questions, or the page will show "instant, cached". The answers, sources and numbers on screen are the real responses.
"""
import argparse
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
W, H = 1000, 640

STEPS = [
    ("A how-to question, with a cited answer", "Give me an example of downloading a blob into a local file with the Azure Python SDK"),
    ("Name two clouds: each is searched for its own product", "Compare S3 with Azure Blob Storage for cheap long-term archival of old backups"),
    ("A service that does not exist: it should say so", "How do I set up the Azure Quantum Bread Oven Service to proof dough overnight?"),
]


def caption(img: Image.Image, text: str) -> Image.Image:
    img = img.convert("RGB")
    d = ImageDraw.Draw(img, "RGBA")
    try:
        font = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    d.rectangle([0, H - 46, W, H], fill=(15, 23, 42, 225))
    d.text((18, H - 36), text, fill=(255, 255, 255, 255), font=font)
    return img


def main() -> None:
    from playwright.sync_api import sync_playwright

    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:3000")
    ap.add_argument("--out", default=str(ROOT / "docs" / "demo.gif"))
    ap.add_argument("--browser", default="msedge", help="msedge, chrome, or chromium (after `playwright install chromium`)")
    a = ap.parse_args()
    frames: list[tuple[Image.Image, int]] = []

    with sync_playwright() as p:
        kw = {"channel": a.browser} if a.browser != "chromium" else {}
        browser = p.chromium.launch(headless=True, **kw)
        page = browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=1, color_scheme="light").new_page()

        def shot(text: str, ms: int) -> None:
            frames.append((caption(Image.open(io.BytesIO(page.screenshot())), text), ms))

        page.goto(a.url, wait_until="networkidle")
        shot("Atlas, an automated walkthrough (real responses, waiting trimmed)", 2600)
        box = page.get_by_label("Your question")
        for i, (title, question) in enumerate(STEPS):
            if i:
                page.reload(wait_until="networkidle")
                box = page.get_by_label("Your question")
            box.click()
            box.fill(question[: len(question) // 2])
            shot(title, 1800)
            box.fill(question)
            shot(title, 1800)
            box.press("Enter")
            page.wait_for_timeout(900)
            shot(title + "  [model working, wait cut]", 1500)
            copy = page.get_by_role("button", name="Copy answer")
            copy.wait_for(timeout=150_000)
            page.wait_for_timeout(1200)
            copy.evaluate("el => el.scrollIntoView({block: 'center'})")  # the answer text sits just above its copy button
            page.wait_for_timeout(600)
            shot(title + "  [answer]", 4200)
            page.mouse.wheel(0, 520)
            page.wait_for_timeout(700)
            shot(title + "  [how it was routed]", 3600)
        browser.close()

    pal = [f.convert("P", palette=Image.ADAPTIVE, colors=128) for f, _ in frames]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    pal[0].save(out, save_all=True, append_images=pal[1:], duration=[d for _, d in frames], loop=0, optimize=True)
    print(f"wrote {out}: {len(frames)} frames, {sum(d for _, d in frames) / 1000:.0f}s, {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
