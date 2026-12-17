# ruff: noqa: E501, S110  (browser test harness: long selector/assert lines are kept readable on one line)
"""Phase 6B browser validation of the local dashboard (Playwright, headless Chromium).

Usage: .venv/bin/python scripts/phase6b_browser_validation.py [http://localhost:8501]
Writes reports/phase6b_browser_validation.json and screenshots under reports/phase6b_screenshots/.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8501"
SHOTS = ROOT / "reports/phase6b_screenshots"
DEMO_OPUS = ROOT / "dashboard/demo_samples/REAL_opus_tile_RN0706-5_Rep1_reg11_0.0"
PAGES = ["🏠 Research overview", "🧾 Sample intelligence", "📈 Spectral laboratory", "🗺️ Hyperspectral explorer",
         "🩺 Quality intelligence", "🧪 Preprocessing sandbox", "🧬 Data provenance", "📤 Sample import",
         "🤖 Research copilot", "📖 Glossary"]  # fmt: skip

results: list[dict] = []
external: list[str] = []
console_errors: list[str] = []


def record(n, name, ok, detail=""):
    results.append({"check": n, "name": name, "passed": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {n:>2}. {name} {detail}")


def settle(page, t=1.5):
    time.sleep(0.4)
    try:
        page.wait_for_selector('[data-testid="stStatusWidget"]', state="detached", timeout=60000)
    except Exception:
        pass
    time.sleep(t)


def goto_page(page, label):
    page.locator('[data-testid="stSidebar"] label').filter(has_text=label).first.click()
    settle(page)


def exceptions(page) -> int:
    return page.locator('[data-testid="stException"]').count()


def ask(page, question):
    box = page.locator('input[aria-label="Ask a question about the current selection"]').first
    box.fill(question)
    box.press("Enter")
    settle(page, 2.5)
    return page.locator('[data-testid="stChatMessage"]').all_inner_texts()


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1500, "height": 1100}, accept_downloads=True)
        page.on(
            "request",
            lambda r: (
                external.append(r.url)
                if urlparse(r.url).hostname not in ("localhost", "127.0.0.1", None)
                and not r.url.startswith(("data:", "blob:"))
                else None
            ),
        )
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        t0 = time.time()
        page.goto(URL)
        page.wait_for_selector("text=FTIR Research Intelligence", timeout=60000)
        settle(page, 3)
        record(
            1,
            "Application loads",
            exceptions(page) == 0,
            f"{time.time() - t0:.1f}s to first render",
        )

        bad = []
        for label in PAGES:
            goto_page(page, label)
            if exceptions(page):
                bad.append(label)
            page.screenshot(
                path=str(
                    SHOTS
                    / f"{PAGES.index(label) + 1:02d}_{label.split(' ', 1)[1].replace(' ', '_')}.png"
                ),
                full_page=False,
            )
        record(
            2,
            "All pages render (10 incl. copilot + glossary)",
            not bad,
            f"failed: {bad}" if bad else "",
        )

        goto_page(page, "🧾 Sample intelligence")
        page.locator('input[aria-label^="🔎 Search samples"]').fill("Owytee")
        page.keyboard.press("Enter")
        settle(page)
        txt = page.locator('[data-testid="stMain"]').inner_text()
        record(
            3,
            "Sample search works",
            "matched on folder name" in txt and "261005" in txt,
            "query 'Owytee' -> sample 261005",
        )
        page.screenshot(path=str(SHOTS / "11_sample_search.png"))

        # 4/5 sample + tile selection propagate (use the search 'Open tile' button = linked navigation)
        page.locator('input[aria-label^="🔎 Search samples"]').fill("reg4_7")
        page.keyboard.press("Enter")
        settle(page)
        page.get_by_role("button", name="Open tile").first.click()
        settle(page, 2.5)
        bar = page.locator(".ctxbar").first.inner_text()
        record(
            4,
            "Sample selection propagates to context bar",
            "261008" in bar,
            bar.replace("\n", " ")[:160],
        )
        record(
            5,
            "Tile selection propagates (search → Open tile → sidebar + context)",
            "eb4f09c680ad" in bar,
            "",
        )

        # 6 pixel selection by clicking the map
        goto_page(page, "🗺️ Hyperspectral explorer")
        gd = page.locator(".js-plotly-plot").first
        pos = gd.evaluate("""g => { const L = g._fullLayout;
            return {x: L.xaxis._offset + L.xaxis.l2p(20), y: L.yaxis._offset + L.yaxis.l2p(6)}; }""")
        gd.click(position=pos)
        settle(page, 2.5)
        bar = page.locator(".ctxbar").first.inner_text()
        detail_tbl = page.locator('[data-testid="stMain"]').inner_text()
        record(6, "Clicking a map pixel selects it and shows its spectrum", "Row 6 · Column 20" in bar and "Row 6 · Column 20" in detail_tbl,
               bar.replace("\n", " ")[:160])  # fmt: skip
        page.screenshot(path=str(SHOTS / "12_pixel_clicked.png"), full_page=True)

        # 7 KPI explanation
        goto_page(page, "🩺 Quality intelligence")
        page.get_by_role("button", name="Explain calculation").nth(2).click()
        settle(page, 1)
        pop = page.locator('[data-testid="stPopoverBody"]').inner_text()
        record(
            7,
            "KPI 'Explain calculation' shows formula + substitution",
            "Formula" in pop and "× 100 =" in pop,
            pop.split("\n")[0][:120],
        )
        page.screenshot(path=str(SHOTS / "13_explain_calculation.png"))
        page.keyboard.press("Escape")
        page.locator(".hero").first.click()
        settle(page, 0.8)

        # 8 charts/metrics update with filters (QC slider)
        cards_before = page.locator(".card .value").all_inner_texts()
        sl = page.get_by_role("slider").first
        sl.focus()
        for _ in range(5):
            sl.press("ArrowLeft")
        settle(page, 2.5)
        cards_after = page.locator(".card .value").all_inner_texts()
        bar = page.locator(".ctxbar").first.inner_text()
        record(8, "Metrics update with the QC threshold slider (2.5 → 2.0)", cards_before != cards_after and "absorbance > 2.5" not in bar and "absorbance > 2" in bar,
               bar.split("QC limit")[-1][:40].replace("\n", " "))  # fmt: skip

        # 9-11 copilot
        goto_page(page, "🤖 Research copilot")
        msgs = ask(page, "What is this sample?")
        record(
            9,
            "Copilot answers a real metadata question",
            any("Sample 261008" in m and "471 decoded camera tiles" in m for m in msgs),
        )
        msgs = ask(page, "What does this calculated percentage mean?")
        record(
            10,
            "Copilot explains a calculated metric with substitution",
            any("× 100 =" in m and "Calculation" in m for m in msgs),
        )
        msgs = ask(page, "What polymer is this?")
        record(
            11,
            "Copilot declines unsupported polymer identification",
            any("No polymer can be identified" in m for m in msgs),
        )
        ask(page, "Why was this pixel flagged?")
        page.screenshot(path=str(SHOTS / "14_copilot.png"), full_page=True)
        btn = page.get_by_role("button", name="Download research summary").first
        btn.scroll_into_view_if_needed()
        settle(page, 1)
        with page.expect_download() as dl:
            btn.click()
        summ = json.loads(Path(dl.value.path()).read_text())
        export_ok = (
            summ["context"]["tile_id"].startswith("eb4f09c680ad") and len(summ["conversation"]) >= 4
        )

        # 12 upload
        goto_page(page, "📤 Sample import")
        page.locator('input[type="file"]').set_input_files(str(DEMO_OPUS))
        settle(page, 4)
        main_txt = page.locator('[data-testid="stMain"]').inner_text()
        page.screenshot(path=str(SHOTS / "15_upload.png"))
        page.locator('[data-testid="stSidebar"] label').filter(
            has_text="Your uploaded sample"
        ).first.click()
        settle(page, 2)
        msgs = ask(page, "What is this sample?")
        record(12, "Uploaded real OPUS tile validates and is exposed to the copilot",
               "Loaded" in main_txt and any("temporary upload" in m for m in msgs))  # fmt: skip

        # 13 export (comparison CSV + research summary JSON)
        goto_page(page, "📈 Spectral laboratory")
        btn2 = page.get_by_role("button", name="Download comparison").first
        btn2.scroll_into_view_if_needed()
        settle(page, 1)
        with page.expect_download() as dl2:
            btn2.click()
        csv_head = Path(dl2.value.path()).read_text().splitlines()[:8]
        record(13, "Local export works (comparison CSV header + research summary JSON)",
               export_ok and any("metric registry" in h for h in csv_head), csv_head[4][:100] if len(csv_head) > 4 else "")  # fmt: skip

        record(
            14,
            "No external network requests",
            not external,
            f"{len(external)} external: {external[:3]}",
        )
        goto_page(page, "🧬 Data provenance")
        prov = page.locator('[data-testid="stMain"]').inner_text()
        record(15, "Existing functionality still operational (provenance, glossary, no exceptions, no console errors)",
               "Lineage of the selected spectrum" in prov and exceptions(page) == 0 and not console_errors,
               f"console errors: {console_errors[:2]}")  # fmt: skip
        b.close()
    out = {"url": URL, "checks": results, "external_requests": external, "console_errors": console_errors,
           "passed": sum(r["passed"] for r in results), "total": len(results)}  # fmt: skip
    (ROOT / "reports/phase6b_browser_validation.json").write_text(json.dumps(out, indent=2))
    print(f"{out['passed']}/{out['total']} checks passed")


if __name__ == "__main__":
    main()
