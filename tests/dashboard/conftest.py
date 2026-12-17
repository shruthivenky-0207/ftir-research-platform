import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DASH = ROOT / "dashboard"
if str(DASH) not in sys.path:
    sys.path.insert(0, str(DASH))

DEMO = DASH / "demo_samples"
REAL_OPUS = ROOT / "data/samples/RN0706-5_Rep1_reg11_0.0"
TRUNCATED_OPUS = ROOT / "data/samples/RN0706-11_Rep1_reg1_13.0"


@pytest.fixture
def block_network(monkeypatch):
    """Fail the test if anything opens a non-loopback network connection."""
    attempts = []
    real_connect = socket.socket.connect

    def guarded(self, address, *a, **k):
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in ("127.0.0.1", "::1", "localhost"):
            attempts.append(host)
            raise AssertionError(f"network connection attempted to {host}")
        return real_connect(self, address, *a, **k)

    monkeypatch.setattr(socket.socket, "connect", guarded)
    return attempts
