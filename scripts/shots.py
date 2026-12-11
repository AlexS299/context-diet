"""Screenshots of a page at several widths in one call, with headless Chrome or Edge. Stdlib only.

  python scripts/shots.py TARGET [--widths 375,1024,1440] [--height 2400] [--out DIR] [--browser PATH]

TARGET is a URL (http, https, file) or a local file. Prints one PNG path per width; read them to check
the layout. One call instead of resize + screenshot per width in a browser tool. For clicks and flows,
use a real browser.

Headless Chrome won't lay a page out narrower than about 500 px, so widths under 500 are shot through
an iframe of exactly that width: the page is the left part of the image. If that part is blank, the site
forbids frames; check that width in a browser instead.
"""
import argparse, os, shutil, subprocess, sys, tempfile
from pathlib import Path

MIN_WINDOW = 500


def find_browser(given=None):
    if given:
        return given
    if os.environ.get("CHROME_PATH"):
        return os.environ["CHROME_PATH"]
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge", "microsoft-edge"):
        if shutil.which(name):
            return shutil.which(name)
    pf = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData")]
    for p in [*(Path(b) / "Google/Chrome/Application/chrome.exe" for b in pf if b),
              *(Path(b) / "Microsoft/Edge/Application/msedge.exe" for b in pf if b),
              Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
              Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")]:
        if p.is_file():
            return str(p)
    return None


def to_url(target):
    p = Path(target)
    return p.resolve().as_uri() if "://" not in target and p.exists() else target


def plan(url, widths, height, out):
    """(width, page to open, window width, png path) per width; narrow widths get an iframe wrapper."""
    jobs = []
    for w in widths:
        png = out / f"shot-{w}.png"
        if w < MIN_WINDOW:
            wrap = out / f"frame-{w}.html"
            wrap.write_text(f'<!doctype html><body style="margin:0;background:#888">'
                            f'<iframe src="{url}" style="border:0;background:#fff;width:{w}px;height:{height}px"></iframe>',
                            encoding="utf-8")
            jobs.append((w, wrap.resolve().as_uri(), MIN_WINDOW + 100, png))
        else:
            jobs.append((w, url, w, png))
    return jobs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target")
    ap.add_argument("--widths", default="375,1024,1440")
    ap.add_argument("--height", type=int, default=2400)
    ap.add_argument("--out", default=None, help="folder for the PNGs (default: a new temp folder)")
    ap.add_argument("--browser", default=None)
    ap.add_argument("--dry-run", action="store_true", help="print the commands, don't run them")
    a = ap.parse_args()
    widths = [int(x) for x in a.widths.split(",") if x.strip()]
    out = Path(a.out or tempfile.mkdtemp(prefix="shots-")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    browser = find_browser(a.browser)
    if not browser and not a.dry_run:
        sys.exit("No Chrome or Edge found. Pass --browser PATH or set CHROME_PATH.")
    profile = tempfile.mkdtemp(prefix="shots-profile-")  # never touches the user's own browser profile
    for w, page, win, png in plan(to_url(a.target), widths, a.height, out):
        cmd = [browser or "chrome", "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
               f"--user-data-dir={profile}", "--virtual-time-budget=4000",
               f"--window-size={win},{a.height}", f"--screenshot={png}", page]
        if a.dry_run:
            print(" ".join(cmd))
            continue
        try:
            subprocess.run(cmd, capture_output=True, timeout=90)
        except subprocess.TimeoutExpired:
            print(f"{w}px: timed out")
            continue
        print(f"{w}px: {png}" if png.is_file() else f"{w}px: no image (is the page reachable?)")
    shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    main()
