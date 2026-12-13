import ssl
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address
from xml.etree import ElementTree

import pytest
from cryptography import x509

from automarc.config import Settings
from automarc.mobile.certs import ensure_certificate
from automarc.mobile.session import MobileSession, detect_lan_ip


def test_certificate(tmp_path):
    cert, key = ensure_certificate(tmp_path, "192.168.1.10")
    original = cert.read_bytes()
    info = x509.load_pem_x509_certificate(original)
    san = info.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert san.get_values_for_type(x509.DNSName) == ["localhost"]
    assert set(san.get_values_for_type(x509.IPAddress)) == {
        IPv4Address("127.0.0.1"),
        IPv4Address("192.168.1.10"),
    }
    ensure_certificate(tmp_path, "192.168.1.10")
    assert original == cert.read_bytes()
    ensure_certificate(tmp_path, "192.168.1.11")
    assert original != cert.read_bytes()
    key.write_bytes(b"broken")
    ensure_certificate(tmp_path, "192.168.1.11")
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key)


def test_session():
    now = datetime.now(UTC)
    session = MobileSession(
        Settings(mobile_lan_ip="10.0.0.2", mobile_token_ttl=30), clock=lambda: now
    )
    assert not session.valid("")
    session.rotate(2)
    pair = session.pairing()
    token = pair["token"]
    assert session.valid(token) and not session.valid("ñ")
    assert pair["http_url"] == f"http://10.0.0.2:8000/mobile#token={token}&batch_id=2"
    assert pair["https_url"] == f"https://10.0.0.2:8443/mobile/live#token={token}&batch_id=2"
    for scheme in ("http", "https"):
        assert ElementTree.fromstring(pair[f"{scheme}_qr_svg"]).tag.endswith("}svg")
    session.rotate(3)
    assert not session.valid(token)
    fresh = session.pairing()["token"]
    now += timedelta(seconds=30)
    assert not session.valid(fresh)
    with pytest.raises(ValueError):
        session.pairing()


def test_offline(monkeypatch):
    def fail(*args):
        raise OSError

    monkeypatch.setattr("socket.socket", fail)
    assert detect_lan_ip() == "127.0.0.1"
