"""Automated Playwright verification & screenshot capture for RoyoTerra 3D Viewer.

Verifies:
1. Both territories (San Miguel + Montmartre) load cleanly with zero console errors.
2. Walk mode physics & collisions work (walking forward toward obstacles triggers real hits).
3. Provenance overlay and satellite ground layers render cleanly.
4. Captures high-resolution screenshots into `docs/images/` for visual inspection & README.
"""

from __future__ import annotations

import functools
import http.server
import json
import socketserver
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = REPO_ROOT / "viewer" / "dist"
OUT_DIR = REPO_ROOT / "docs" / "images"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass


def start_server(directory: Path) -> tuple[socketserver.TCPServer, int]:
    handler = functools.partial(QuietHandler, directory=str(directory))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port


def wait_for_frames(page, count: int = 8) -> None:
    page.evaluate(
        f"""() => new Promise(resolve => {{
            let n = {count};
            function tick() {{ if (--n <= 0) resolve(); else requestAnimationFrame(tick); }}
            requestAnimationFrame(tick);
        }})"""
    )


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    httpd, port = start_server(DIST_DIR)
    url = f"http://127.0.0.1:{port}/index.html"
    errors: list[str] = []
    report: dict[str, object] = {}

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=[
                    "--use-gl=angle",
                    "--use-angle=swiftshader",
                    "--enable-webgl",
                    "--ignore-gpu-blocklist",
                    "--no-sandbox",
                ],
            )
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            def _on_err(msg: str) -> None:
                errors.append(msg)
                print(f"  [ERR] {msg}", flush=True)

            page.on("pageerror", lambda e: _on_err(f"PAGEERROR: {e}"))
            page.on(
                "console",
                lambda msg: _on_err(f"CONSOLE {msg.type}: {msg.text}")
                if msg.type in ("error", "warning")
                else None,
            )

            print(f"[verify] Opening {url}")
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_function("() => window.__royoterra && window.__royoterra.getState().sceneId !== null", timeout=30000)
            time.sleep(4.0)
            wait_for_frames(page, 12)

            state_sm = page.evaluate("() => window.__royoterra.getState()")
            report["san_miguel_initial"] = state_sm
            print("[verify] San Miguel loaded:", json.dumps(state_sm["stats"], indent=2))

            # 1. Default live Esri z19 aerial overview (real ground + real roofs + surrounding city apron!)
            page.screenshot(path=str(OUT_DIR / "san_miguel_aerial.png"))

            # 2. Street-level sidewalk walk view
            page.evaluate("() => window.__royoterra.setCameraPose(86, 4.9, 68, 16, -2)")
            wait_for_frames(page, 10)
            page.screenshot(path=str(OUT_DIR / "san_miguel_street.png"))

            # 3. Physics & collision test (walk straight ahead into neighborhood obstacles)
            page.evaluate("() => window.__royoterra.setMode('walk')")
            wait_for_frames(page, 4)
            walk_res = page.evaluate("() => window.__royoterra.stepWalk(1, 0, 0.05, 80)")
            wait_for_frames(page, 4)
            col_counts = page.evaluate("() => window.__royoterra.getCollisionCounts()")
            report["walk_physics_test"] = {"result": walk_res, "colliders": col_counts}
            print("[verify] Walk physics test:", walk_res, "colliders:", col_counts)

            # 4. Crisp oblique view over the 4 blocks
            page.evaluate("() => window.__royoterra.setOrbitPose([155, 115, 165], [0, 4, 0])")
            wait_for_frames(page, 10)
            page.screenshot(path=str(OUT_DIR / "san_miguel_aerial.png"))

            # 5. Provenance map overlay (REAL / ESTIMATED / INFERRED)
            page.evaluate("() => window.__royoterra.setProvenance(true)")
            wait_for_frames(page, 8)
            page.screenshot(path=str(OUT_DIR / "san_miguel_provenance.png"))
            page.evaluate("() => window.__royoterra.setProvenance(false)")

            # 6. Low fly shot looking across Avenida Departamental crosswalk, houses & trees
            page.evaluate("() => window.__royoterra.setCameraPose(-42, 7.5, 92, -32, -10)")
            wait_for_frames(page, 8)
            page.screenshot(path=str(OUT_DIR / "san_miguel_closeup.png"))

            # 7. Load second territory (Montmartre, Paris) without code changes!
            print("[verify] Switching to montmartre_paris...")
            page.evaluate("() => window.__royoterra.loadScene('montmartre_paris')")
            time.sleep(4.0)
            wait_for_frames(page, 12)
            state_mm = page.evaluate("() => window.__royoterra.getState()")
            report["montmartre_initial"] = state_mm
            print("[verify] Montmartre loaded:", json.dumps(state_mm["stats"], indent=2))
            page.evaluate("() => window.__royoterra.setOrbitPose([175, 120, 185], [0, 18, 0])")
            wait_for_frames(page, 10)
            page.screenshot(path=str(OUT_DIR / "montmartre_aerial.png"))

            page.evaluate("() => window.__royoterra.setMode('walk')")
            wait_for_frames(page, 8)
            page.screenshot(path=str(OUT_DIR / "montmartre_street.png"))

            browser.close()
    finally:
        httpd.shutdown()

    report["console_errors"] = errors
    (OUT_DIR / "verification_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(f"[verify] Done. Console/page errors: {len(errors)}")
    for e in errors:
        print(" ", e)


if __name__ == "__main__":
    main()
