"""[16][17][18][19][20] The dashboard runs with no credentials and makes no AWS/Databricks/external calls."""

import os
import subprocess
import sys
import time
import urllib.request

import pytest
from conftest import DASH, ROOT

PAGES = ["Research Overview", "Particle Analytics", "Location Comparison", "Location Profiles", "Particle Explorer",
         "Sample Intelligence", "Spectral Explorer", "Hyperspectral Imaging", "Spectral Similarity", "Particle Quality", "Spectral Quality",
         "Anomaly Investigation", "Preprocessing Laboratory", "Research Copilot", "Data Provenance",
         "Analytical Methodology", "Sample Management", "Glossary", "System Information"]  # fmt: skip


@pytest.mark.parametrize("page", PAGES)
def test_16_to_19_every_page_runs_without_network_or_credentials(page, block_network, monkeypatch):
    for k in list(os.environ):
        if k.startswith(("AWS_", "DATABRICKS_")):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", "/nonexistent")
    monkeypatch.setenv("DATABRICKS_CONFIG_FILE", "/nonexistent")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(DASH / "app.py"), default_timeout=120)
    at.session_state["page"] = page
    at.run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert at.session_state["page"] == page  # the requested page really rendered
    assert block_network == []  # no non-loopback connection attempted


def test_17_18_no_cloud_sdk_in_dashboard_code():
    # cloud_bootstrap.py is the Databricks-App-only volume reader (imported only when FTIR_BUNDLE_VOLUME is set)
    src = "".join(p.read_text() for p in DASH.rglob("*.py") if p.name != "cloud_bootstrap.py")
    for banned in (
        "boto3",
        "botocore",
        "databricks",
        "WorkspaceClient",
        "s3fs",
        "silver_reader",
        "clients import",
    ):
        assert banned not in src, banned


def test_19_no_external_upload_or_telemetry_config():
    cfg = (ROOT / ".streamlit/config.toml").read_text()
    assert 'address = "localhost"' in cfg and "gatherUsageStats = false" in cfg
    assert 'toolbarMode = "viewer"' in cfg  # no Deploy button (external hosting)


def test_20_streamlit_starts_locally_and_shuts_down(tmp_path):
    port = 8599
    log = (tmp_path / "st.log").open("w")
    p = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(DASH / "app.py"), "--server.port", str(port),
                          "--server.headless", "true", "--browser.gatherUsageStats", "false"],
                         cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)  # fmt: skip
    try:
        ok = False
        for _ in range(60):
            try:
                with urllib.request.urlopen(
                    f"http://localhost:{port}/_stcore/health", timeout=2
                ) as r:  # noqa: S310
                    ok = r.read().decode().strip() == "ok"
                    break
            except OSError:
                time.sleep(0.5)
        assert ok, "Streamlit health endpoint did not respond"
    finally:
        p.terminate()
        p.wait(timeout=15)
    assert p.returncode is not None


def test_cloud_bootstrap_only_imported_in_databricks_app():
    app = (DASH / "app.py").read_text()
    i = app.index("import cloud_bootstrap")
    assert 'if os.environ.get("FTIR_BUNDLE_VOLUME")' in app[:i]
    assert "FTIR_BUNDLE_VOLUME" not in os.environ
