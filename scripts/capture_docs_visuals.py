# ruff: noqa: E501
"""README / GitHub ページ用ビジュアル資産の完全隔離生成スクリプト。

設計原則 (Opus 監査 F1/F2/F4 準拠):
1. `frontend/dist` を上書きしない (`npx vite build --outDir <tmpdir>`)。
2. `vite preview` は使わず Python 標準 `ThreadingHTTPServer` で静的配信のみ行う
   (proxy 継承による本番 `127.0.0.1:8001` 接続経路を物理的に遮断)。
3. Playwright `service_workers="block"` + `context.route_web_socket()` 全遮断 +
   `context.route("**/*")` で未定義 `/api/*` や外部ホストへの通信を 1 件でも検知したら
   ファイル書込前に非ゼロ終了する。`pageerror` も異常終了とする。
4. 出力 WebP は合計 600 KB 未満を強制する。
5. 併せて GitHub Social Preview 用 PNG (1280x640) を `data/scratch/` へ生成できる。

実行例:
    uv run python scripts/capture_docs_visuals.py
"""

from __future__ import annotations

import argparse
import base64
import functools
import http.server
import json
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.sync_api import Route, WebSocketRoute, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.docs_visuals_fixtures import SAMPLE_NOW, build_api_mocks  # noqa: E402

FRONTEND_DIR = REPO_ROOT / "frontend"
ASSETS_DIR = REPO_ROOT / "docs" / "assets"
ICON_512 = FRONTEND_DIR / "public" / "pwa" / "icon-512.png"
DEFAULT_SOCIAL_PNG = REPO_ROOT / "data" / "scratch" / "kuebiko_social_preview_1280x640.png"
TOTAL_WEBP_BUDGET_BYTES = 600 * 1024


@dataclass(frozen=True)
class CaptureTarget:
    name: str
    url_path: str
    out_filename: str
    wait_selector: str
    viewport_height: int = 780


TARGETS: tuple[CaptureTarget, ...] = (
    CaptureTarget(
        name="dashboard",
        url_path="/app/",
        out_filename="ui-dashboard.webp",
        wait_selector="text=今日の必読トリアージ",
        viewport_height=820,
    ),
    CaptureTarget(
        name="threat-situation",
        url_path="/app/threat-situation?view=basis&sub=review#situation=sit_example_edge_cve",
        out_filename="ui-threat-situation.webp",
        wait_selector="text=根拠となる証拠",
        viewport_height=820,
    ),
    CaptureTarget(
        name="eventnews",
        url_path="/app/eventnews",
        out_filename="ui-eventnews.webp",
        wait_selector="text=公開エッジ機器の認証回避脆弱性",
        viewport_height=795,
    ),
)


class _SpaHandler(http.server.SimpleHTTPRequestHandler):
    """プロキシ機能を持たない純粋な静的 SPA 配信ハンドラ (`/app/` base 対応)。"""

    def translate_path(self, path: str) -> str:
        parsed = urlparse(path).path
        rel = parsed
        if rel == "/app" or rel.startswith("/app/"):
            rel = rel[len("/app") :] or "/"
        rel = rel.lstrip("/")
        base = Path(self.directory or ".")
        candidate = (base / rel).resolve()
        try:
            candidate.relative_to(base.resolve())
        except ValueError:
            return str(base / "index.html")
        if rel and candidate.is_file():
            return str(candidate)
        return str(base / "index.html")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class _ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def _build_frontend_to_temp(out_dir: Path) -> None:
    subprocess.run(
        ["npx", "vite", "build", "--outDir", str(out_dir), "--emptyOutDir"],
        cwd=FRONTEND_DIR,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _start_static_server(dist_dir: Path) -> tuple[_ThreadingServer, int]:
    handler = functools.partial(_SpaHandler, directory=str(dist_dir))
    server = _ThreadingServer(("127.0.0.1", 0), handler)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _frame_and_encode_webp(raw_png: bytes, out_webp: Path, browser: Any, cwebp_bin: str) -> int:
    """GitHub は style 属性を除去するため、枠線・角丸・合成データ表記を画像へ焼き込む。"""
    b64 = base64.b64encode(raw_png).decode("ascii")
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  html, body {{ margin: 0; padding: 0; background: transparent; }}
  .wrap {{
    position: relative;
    display: inline-block;
    border-radius: 12px;
    overflow: hidden;
    border: 1px solid #30363d;
    background: #0d1117;
    line-height: 0;
  }}
  img {{ display: block; width: 1200px; height: auto; }}
  .pill {{
    position: absolute;
    left: 16px;
    bottom: 14px;
    font-family: -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Noto Sans JP", sans-serif;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.02em;
    color: #c9d1d9;
    background: rgba(13, 17, 23, 0.9);
    border: 1px solid rgba(139, 148, 158, 0.45);
    border-radius: 999px;
    padding: 4px 10px;
    line-height: 1.2;
  }}
</style></head>
<body>
  <div class="wrap" id="frame">
    <img src="data:image/png;base64,{b64}" alt="frame" />
    <span class="pill">Sample data / 合成データ</span>
  </div>
</body></html>"""
    ctx = browser.new_context(viewport={"width": 1240, "height": 1100}, device_scale_factor=2)
    page = ctx.new_page()
    try:
        page.set_content(html, wait_until="load")
        framed_png = page.locator("#frame").screenshot(type="png")
    finally:
        ctx.close()

    with tempfile.NamedTemporaryFile(suffix=".png", delete=True) as tmp_in:
        tmp_in.write(framed_png)
        tmp_in.flush()
        subprocess.run(
            [cwebp_bin, "-q", "82", "-m", "6", "-quiet", tmp_in.name, "-o", str(out_webp)],
            check=True,
        )
    return out_webp.stat().st_size


def _render_social_preview(out_png: Path, browser: Any) -> int:
    icon_b64 = base64.b64encode(ICON_512.read_bytes()).decode("ascii")
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0; padding: 0; width: 1280px; height: 640px; overflow: hidden;
    font-family: -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Noto Sans JP", "Segoe UI", sans-serif;
    background: #0b0f17;
    color: #e6edf3;
  }}
  .canvas {{
    position: relative;
    width: 1280px; height: 640px;
    padding: 84px 96px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    background:
      radial-gradient(circle at 86% 18%, rgba(56, 139, 253, 0.22), transparent 44%),
      radial-gradient(circle at 12% 90%, rgba(46, 160, 67, 0.14), transparent 46%),
      linear-gradient(135deg, #0b0f17 0%, #111827 55%, #0d1117 100%);
  }}
  .grid {{
    position: absolute; inset: 0;
    background-image:
      linear-gradient(rgba(139, 148, 158, 0.06) 1px, transparent 1px),
      linear-gradient(90deg, rgba(139, 148, 158, 0.06) 1px, transparent 1px);
    background-size: 40px 40px;
    pointer-events: none;
  }}
  .top {{
    position: relative; z-index: 1;
    display: flex; align-items: center; gap: 36px;
  }}
  .logo {{
    width: 136px; height: 136px;
    border-radius: 28px;
    border: 1px solid rgba(139, 148, 158, 0.32);
    box-shadow: 0 18px 40px rgba(0, 0, 0, 0.45);
  }}
  .brand-row {{ display: flex; align-items: baseline; gap: 20px; }}
  h1 {{ margin: 0; font-size: 72px; font-weight: 800; letter-spacing: -0.02em; color: #f0f6fc; }}
  .jp-name {{ font-size: 32px; font-weight: 600; color: #8b949e; letter-spacing: 0.08em; }}
  .en-sub {{ margin: 12px 0 0; font-size: 28px; font-weight: 600; color: #79c0ff; }}
  .ja-sub {{ margin: 10px 0 0; font-size: 24px; font-weight: 500; color: #c9d1d9; }}
  .mid {{
    position: relative; z-index: 1;
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px;
  }}
  .card {{
    background: rgba(22, 27, 34, 0.78);
    border: 1px solid rgba(139, 148, 158, 0.25);
    border-radius: 14px;
    padding: 20px 22px;
  }}
  .card-k {{ font-size: 14px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; color: #58a6ff; }}
  .card-v {{ margin-top: 8px; font-size: 20px; font-weight: 600; color: #f0f6fc; line-height: 1.35; }}
  .foot {{
    position: relative; z-index: 1;
    display: flex; justify-content: space-between; align-items: center;
    font-size: 17px; color: #8b949e;
    border-top: 1px solid rgba(139, 148, 158, 0.2);
    padding-top: 20px;
  }}
  .tag {{ color: #c9d1d9; font-weight: 600; }}
</style></head>
<body>
  <div class="canvas">
    <div class="grid"></div>
    <div class="top">
      <img class="logo" src="data:image/png;base64,{icon_b64}" alt="Kuebiko" />
      <div>
        <div class="brand-row"><h1>Kuebiko</h1><span class="jp-name">久延毘古</span></div>
        <p class="en-sub">Self-Hosted Local-LLM CTI Workbench</p>
        <p class="ja-sub">日本向け脅威インテリジェンス収集・構造化・情勢分析基盤</p>
      </div>
    </div>
    <div class="mid">
      <div class="card">
        <div class="card-k">Local-First LLM</div>
        <div class="card-v">Ollama + 3-Layer Denylist<br/>2-Lane Independent Triage</div>
      </div>
      <div class="card">
        <div class="card-k">Grounded Analysis</div>
        <div class="card-v">Event News &amp; ACH Ledger<br/>Victim &amp; IOC Curation Seam</div>
      </div>
      <div class="card">
        <div class="card-k">Analyst Outputs</div>
        <div class="card-v">Discord BLUF &amp; React SPA<br/>STIX 2.1 · 3-Tier Isolation</div>
      </div>
    </div>
    <div class="foot">
      <span class="tag">MIT License · Python 3.12 · FastAPI · React · PostgreSQL 16</span>
      <span>github.com/kamonegi13/kuebiko</span>
    </div>
  </div>
</body></html>"""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    ctx = browser.new_context(viewport={"width": 1280, "height": 640}, device_scale_factor=1)
    page = ctx.new_page()
    try:
        page.set_content(html, wait_until="load")
        page.screenshot(path=str(out_png), type="png")
    finally:
        ctx.close()
    return out_png.stat().st_size


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate isolated docs UI WebPs and social preview PNG"
    )
    parser.add_argument("--social-out", type=Path, default=DEFAULT_SOCIAL_PNG)
    parser.add_argument("--skip-ui", action="store_true")
    parser.add_argument("--skip-social", action="store_true")
    args = parser.parse_args()

    cwebp_bin = shutil.which("cwebp")
    if not args.skip_ui and not cwebp_bin:
        print("ERROR: cwebp command not found", file=sys.stderr)
        return 1

    mocks = build_api_mocks()
    violations: list[str] = []
    page_errors: list[str] = []
    staged_pngs: list[tuple[CaptureTarget, bytes]] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            if not args.skip_ui:
                with tempfile.TemporaryDirectory(prefix="kuebiko_docs_dist_") as tmpdir:
                    dist_dir = Path(tmpdir)
                    print("Building frontend to temp dir...", flush=True)
                    _build_frontend_to_temp(dist_dir)
                    print("Starting proxy-free local static server...", flush=True)
                    server, port = _start_static_server(dist_dir)
                    origin = f"http://127.0.0.1:{port}"
                    try:
                        for target in TARGETS:
                            ctx = browser.new_context(
                                viewport={"width": 1200, "height": target.viewport_height},
                                device_scale_factor=2,
                                color_scheme="dark",
                                locale="ja-JP",
                                timezone_id="Asia/Tokyo",
                                service_workers="block",
                                reduced_motion="reduce",
                            )

                            def _handle_ws(ws: WebSocketRoute) -> None:
                                # connect_to_server() は呼ばず、ソケットも閉じないことで
                                # frontend の useWebSocket 再接続ループと本番接続の両方を防ぐ。
                                return

                            ctx.route_web_socket("**/*", _handle_ws)

                            def _handle_route(route: Route) -> None:
                                url = route.request.url
                                parsed = urlparse(url)
                                req_origin = f"{parsed.scheme}://{parsed.netloc}"
                                if req_origin != origin:
                                    # index.html の Google Fonts CSS のみ空 CSS でローカル応答 (外部通信ゼロ)
                                    if parsed.netloc in {
                                        "fonts.googleapis.com",
                                        "fonts.gstatic.com",
                                    }:
                                        route.fulfill(status=200, content_type="text/css", body="")
                                        return
                                    violations.append(f"EXTERNAL_REQUEST: {url}")
                                    route.abort("blockedbyclient")
                                    return
                                if parsed.path.startswith("/api/"):
                                    if parsed.path in mocks:
                                        route.fulfill(
                                            status=200,
                                            content_type="application/json; charset=utf-8",
                                            body=json.dumps(mocks[parsed.path], ensure_ascii=False),
                                        )
                                        return
                                    violations.append(f"UNMOCKED_API: {parsed.path} ({url})")
                                    route.abort("blockedbyclient")
                                    return
                                route.continue_()

                            ctx.route("**/*", _handle_route)
                            page = ctx.new_page()
                            page.add_init_script(
                                f"""
                                window.__READ_ONLY__ = false;
                                window.__AUTHENTICATED__ = false;
                                window.__AUTH_AVAILABLE__ = false;
                                window.__PUBLIC_SITE_ORIGIN__ = "";
                                try {{ localStorage.setItem("kuebiko-theme", "dark"); }} catch (_) {{}}
                                document.addEventListener("DOMContentLoaded", () => {{
                                  if (document.documentElement) document.documentElement.setAttribute("data-theme", "dark");
                                }});
                                const fixedNow = new Date("{SAMPLE_NOW}").valueOf();
                                const RealDate = Date;
                                class FixedDate extends RealDate {{
                                  constructor(...a) {{ super(...(a.length ? a : [fixedNow])); }}
                                  static now() {{ return fixedNow; }}
                                }}
                                window.Date = FixedDate;
                                """
                            )
                            page.on(
                                "pageerror",
                                lambda err, t=target.name: page_errors.append(f"{t}: {err}"),
                            )
                            print(f"Capturing {target.name} ({target.url_path})...", flush=True)
                            page.goto(
                                f"{origin}{target.url_path}",
                                wait_until="domcontentloaded",
                                timeout=20000,
                            )
                            page.add_style_tag(
                                content="*, *::before, *::after { animation: none !important; transition: none !important; }"
                            )
                            try:
                                page.wait_for_selector(target.wait_selector, timeout=12000)
                            except Exception as exc:
                                snippet = page.locator("body").inner_text()[:400]
                                print(
                                    f"WAIT TIMEOUT {target.name}: {exc}\n"
                                    f"  violations={violations}\n  page_errors={page_errors}\n"
                                    f"  body={snippet!r}",
                                    file=sys.stderr,
                                    flush=True,
                                )
                                raise
                            page.wait_for_timeout(600)
                            raw_png = page.screenshot(type="png", full_page=False)
                            staged_pngs.append((target, raw_png))
                            ctx.close()
                    finally:
                        server.server_close()

                if violations or page_errors:
                    for v in violations:
                        print(f"ISOLATION VIOLATION: {v}", file=sys.stderr)
                    for e in page_errors:
                        print(f"PAGE ERROR: {e}", file=sys.stderr)
                    return 2

                ASSETS_DIR.mkdir(parents=True, exist_ok=True)
                total_bytes = 0
                assert cwebp_bin is not None
                for target, raw_png in staged_pngs:
                    out_path = ASSETS_DIR / target.out_filename
                    size = _frame_and_encode_webp(raw_png, out_path, browser, cwebp_bin)
                    total_bytes += size
                    print(f"OK {out_path.relative_to(REPO_ROOT)}: {size / 1024:.1f} KB")

                if total_bytes > TOTAL_WEBP_BUDGET_BYTES:
                    print(
                        f"ERROR: total WebP size {total_bytes} exceeds budget {TOTAL_WEBP_BUDGET_BYTES}",
                        file=sys.stderr,
                    )
                    return 3
                print(f"Total UI WebP size: {total_bytes / 1024:.1f} KB (budget < 600 KB)")

            if not args.skip_social:
                sp_size = _render_social_preview(args.social_out, browser)
                print(f"OK social preview {args.social_out}: {sp_size / 1024:.1f} KB")
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
