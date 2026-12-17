# ruff: noqa: E501, S110  (browser test harness: long selector/assert lines are kept readable on one line)
"""Phase 6C browser walkthrough: sample → tile → pixel → ROI → anomalies → evidence → preprocessing → copilot → export.

Usage: .venv/bin/python scripts/phase6c_browser_validation.py [http://localhost:8501]
Writes reports/phase6c_browser_validation.json and screenshots under reports/phase6c_screenshots/.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8501"
SHOTS = ROOT / "reports/phase6c_screenshots"
results, external, console_errors, timings = [], [], [], {}


def record(n, name, ok, detail=""):
    results.append({"step": n, "name": name, "passed": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {n:>2}. {name} | {str(detail)[:200]}")


def settle(page, t=1.5):
    time.sleep(0.4)
    try:
        page.wait_for_selector('[data-testid="stStatusWidget"]', state="detached", timeout=90000)
    except Exception:
        pass
    time.sleep(t)


def goto(page, label):
    t0 = time.time()
    page.locator('[data-testid="stSidebar"] label').filter(has_text=label).first.click()
    settle(page)
    timings[label] = round(time.time() - t0, 2)


def ctxbar(page):
    return page.locator(".ctxbar").first.inner_text().replace("\n", " ")


def main_text(page):
    return page.locator('[data-testid="stMain"]').inner_text()


def ask(page, q):
    box = page.locator('input[aria-label="Ask a question about the current selection"]').first
    box.fill(q)
    box.press("Enter")
    settle(page, 2.5)
    return page.locator('[data-testid="stChatMessage"]').all_inner_texts()


def cell_xy(gd, row, col):
    return gd.evaluate(
        f"g => {{ const L = g._fullLayout; const r = g.getBoundingClientRect(); return {{x: r.left + L.xaxis._offset + L.xaxis.l2p({col}), y: r.top + L.yaxis._offset + L.yaxis.l2p({row})}}; }}"
    )


def select_box(page, label, option):
    page.locator('[data-testid="stSidebar"] [data-testid="stSelectbox"]').filter(
        has_text=label
    ).first.click()
    time.sleep(0.6)
    page.get_by_role("option", name=option).first.click()
    settle(page, 2)


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1500, "height": 1150}, accept_downloads=True)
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
        page.goto(URL)
        page.wait_for_selector("text=FTIR Research Intelligence", timeout=60000)
        settle(page, 3)

        # 1 select sample
        goto(page, "🗺️ Hyperspectral explorer")
        select_box(page, "Sample", "Sample 261009 (RN0706-11 · Rep1)")
        bar = ctxbar(page)
        record(1, "Select sample (sidebar) → context", "Sample 261009" in bar, bar)
        # 2 select tile
        tile_box = (
            page.locator('[data-testid="stSidebar"] [data-testid="stSelectbox"]')
            .filter(has_text="Camera tile")
            .first
        )
        tile_box.click()
        time.sleep(0.6)
        opts = page.get_by_role("option").all_inner_texts()
        page.get_by_role("option").nth(len(opts) - 1).click()
        settle(page, 2)
        bar2 = ctxbar(page)
        record(
            2,
            "Select tile (sidebar) → context tile changes",
            bar2.split("Tile")[1][:16] != bar.split("Tile")[1][:16],
            bar2,
        )
        # 3 click pixel
        gd = page.locator(".js-plotly-plot").first
        xy = cell_xy(gd, 9, 21)
        page.mouse.click(xy["x"], xy["y"])
        settle(page, 2.5)
        bar = ctxbar(page)
        txt = main_text(page)
        record(
            3,
            "Click pixel → spectrum, QC flags, metadata",
            "Row 9 · Column 21" in bar
            and "Row 9 · Column 21 (dotted)" in txt
            and "tool: get_qc_flags" in txt,
            bar,
        )
        page.screenshot(path=str(SHOTS / "01_pixel.png"), full_page=True)
        # 4 ROI by box drag
        page.get_by_text("Drag to draw a region of interest").first.click()
        settle(page, 2)
        gd = page.locator(".js-plotly-plot").first
        a, z = cell_xy(gd, 2, 3), cell_xy(gd, 10, 12)
        page.mouse.move(a["x"], a["y"])
        page.mouse.down()
        page.mouse.move((a["x"] + z["x"]) / 2, (a["y"] + z["y"]) / 2, steps=5)
        page.mouse.move(z["x"], z["y"], steps=5)
        page.mouse.up()
        settle(page, 2.5)
        bar = ctxbar(page)
        page.get_by_role("tab", name="▭ Region of interest").click()
        settle(page, 1)
        txt = main_text(page)
        record(
            4,
            "Drag box → ROI (rows 2–10 × cols 3–12) with statistics",
            "ROI rows 2–10 × cols 3–12" in bar
            and "Pixels in ROI" in txt
            and "Quality in the ROI" in txt,
            bar,
        )
        page.screenshot(path=str(SHOTS / "02_roi.png"), full_page=True)
        page.get_by_role("tab", name="🧩 Neighbourhood").click()
        settle(page, 1)
        txt = main_text(page)
        record(
            5,
            "Neighbourhood comparison (3×3) for the clicked pixel",
            "Neighbours used" in txt and "Difference spectrum" in txt,
            "",
        )
        # 6 anomalies
        goto(page, "🔍 Anomaly investigator")
        txt = main_text(page)
        record(
            6,
            "Detect anomalies (robust distance map + ranked table)",
            "scored pixels flagged" in txt and "Evidence for Row 9 · Column 21" in txt,
            txt[txt.find("pixels flagged") - 30 : txt.find("pixels flagged") + 40],
        )
        page.get_by_text("PCA reconstruction error").first.click()
        settle(page, 2.5)
        txt = main_text(page)
        record(
            7,
            "Switch method to PCA (parameters recomputed)",
            "components fitted on" in txt,
            txt[txt.find("components fitted") : txt.find("components fitted") + 90],
        )
        # 8 inspect evidence: select top row in ranked table then Inspect
        grid = page.locator('[data-testid="stDataFrame"]').first
        box = grid.bounding_box()
        page.mouse.click(
            box["x"] + 8, box["y"] + 36 + 18
        )  # row-selection checkbox of first data row
        settle(page, 1.5)
        insp = page.get_by_role("button", name="Inspect")
        picked = insp.first.inner_text() if insp.count() else ""
        if insp.count():
            insp.first.click()
            settle(page, 2.5)
        txt = main_text(page)
        target = picked.replace("Inspect ", "").strip()
        record(
            8,
            "Inspect top anomaly → evidence (original vs reference, difference, bands, 3-method table)",
            bool(target)
            and f"Evidence for {target}" in txt
            and "contribute to the score" in txt
            and "The three methods for this pixel" in txt,
            target,
        )
        page.screenshot(path=str(SHOTS / "03_anomaly_evidence.png"), full_page=True)
        # 9 preprocessing
        goto(page, "🧪 Preprocessing sandbox")
        txt = main_text(page)
        cfg_before = (re.findall(r"config id ([0-9a-f]{16})", txt) + ["", ""])[
            1
        ]  # [0] static trial-Gold text, [1] config A
        page.locator('[data-testid="stCheckbox"]').filter(
            has_text="Savitzky–Golay smoothing"
        ).first.click()
        settle(page, 2.5)
        txt = main_text(page)
        cfg_after = (re.findall(r"config id ([0-9a-f]{16})", txt) + ["", ""])[1]
        record(
            9,
            "Preprocessing: toggle smoothing on A → new config id, comparison table, sensitivity chart",
            cfg_before
            and cfg_after
            and cfg_before != cfg_after
            and "Rank configurations by" in txt
            and "Quality-threshold sensitivity" in txt,
            f"{cfg_before} → {cfg_after}",
        )
        page.screenshot(path=str(SHOTS / "04_sandbox.png"), full_page=True)
        with page.expect_download() as dl:
            page.get_by_role("button", name="Export configuration A result").first.click()
        doc = json.loads(Path(dl.value.path()).read_text())
        record(
            10,
            "Export sandbox result (config, lineage, label)",
            doc["config"]["smoothing"]["method"] == "savgol"
            and doc["lineage"]["tile_sha256"]
            and "not laboratory-approved" in doc["label"],
            f"config {doc['config_id']}, spectrum {doc['lineage']['spectrum_id'][:20]}…",
        )
        # 11 copilot
        goto(page, "🤖 Research copilot")
        qs = {
            "Why is this pixel unusual?": "score of",
            "How does it differ from its neighbors?": "measured neighbours",
            "Compare this ROI against the entire tile.": "rows 2–10 × columns 3–12",
            "Did smoothing alter important peaks?": "Savitzky–Golay",
            "How many spectra would a QC threshold of 2.0 exclude?": "exact only at 2.5",
            "What polymer is this?": "No polymer can be identified",
        }
        bad = []
        for q, must in qs.items():
            msgs = ask(page, q)
            if not any(must in m for m in msgs[:2]):  # newest first
                bad.append(q)
        record(
            11,
            "Copilot answers 6C questions from shared state (and declines polymer ID)",
            not bad,
            f"failed: {bad}" if bad else f"{len(qs)} questions",
        )
        page.screenshot(path=str(SHOTS / "05_copilot.png"), full_page=True)
        with page.expect_download() as dl2:
            page.get_by_role("button", name="Download research summary").first.click()
        summ = json.loads(Path(dl2.value.path()).read_text())
        record(
            12,
            "Export research summary (context incl. ROI and anomaly settings)",
            summ["context"]["roi"] == [2, 10, 3, 12] and summ["context"]["anomaly_method"] == "pca",
            json.dumps(
                {k: summ["context"][k] for k in ("roi", "anomaly_method", "pixel_row", "pixel_col")}
            ),
        )
        bad_pages = []
        for label in [
            "🏠 Research overview",
            "🧾 Sample intelligence",
            "📈 Spectral laboratory",
            "🩺 Quality intelligence",
            "🧬 Data provenance",
            "📤 Sample import",
            "📖 Glossary",
        ]:
            goto(page, label)
            if page.locator('[data-testid="stException"]').count():
                bad_pages.append(label)
        record(13, "Existing pages still render without exceptions", not bad_pages, bad_pages)
        record(
            14,
            "No external network requests; no console errors",
            not external and not console_errors,
            f"{len(external)} external, {len(console_errors)} console errors {console_errors[:2]}",
        )
        b.close()
    out = {
        "url": URL,
        "steps": results,
        "page_switch_seconds": timings,
        "external_requests": external,
        "console_errors": console_errors,
        "passed": sum(r["passed"] for r in results),
        "total": len(results),
    }
    (ROOT / "reports/phase6c_browser_validation.json").write_text(json.dumps(out, indent=2))
    print(f"{out['passed']}/{out['total']} steps passed; page switch seconds: {timings}")


if __name__ == "__main__":
    main()
