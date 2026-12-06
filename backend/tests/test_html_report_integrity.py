"""HTML report integrity and provenance (docs/html-report-review.md § 4.10):
the embedded manifest describes the payload exactly, the Ed25519 signature
covers every byte but itself, and a changed file fails both checks."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from models.report_layout import SectionType
from tests.report_factories import _engagement, _evidence, _finding, _profile, _section
from utils.reports import HTMLReportGenerator
from utils.reports import report_signing

def _build():
    f = _finding("SQLi", "CRITICAL", evidence=[_evidence(original_filename="dump.pcap", description="traffic")])
    return HTMLReportGenerator(_engagement(default="C"), [_section(SectionType.FINDINGS, "Findings")], [f], [], [],
                               None, marking_profile=_profile())


_SEED = base64.b64encode(bytes(range(32))).decode()


@pytest.fixture
def signing_key(monkeypatch):
    monkeypatch.setenv("REPORT_SIGNING_KEY", _SEED)
    report_signing._signing_key.cache_clear()
    yield report_signing.public_key_info()
    report_signing._signing_key.cache_clear()


@pytest.fixture
def no_signing_key(monkeypatch):
    monkeypatch.delenv("REPORT_SIGNING_KEY", raising=False)
    report_signing._signing_key.cache_clear()
    yield
    report_signing._signing_key.cache_clear()


def _parts(html):
    m = re.search(r"window\.__REPORT__ = (.*?);\nwindow\.__MANIFEST__ = (.*?);\n", html, re.S)
    return m.group(1), json.loads(m.group(2))


def test_manifest_describes_the_payload_and_the_file(no_signing_key):
    gen = _build()
    html = gen.generate()
    payload, manifest = _parts(html)
    assert manifest == gen.manifest
    assert manifest["payload_sha256"] == hashlib.sha256(payload.encode("utf-8")).hexdigest()
    assert manifest["format"] == "redwire-html-report/1" and manifest["signing_key_id"] is None
    assert manifest["counts"] == {"findings": 1, "testcases": 0, "cleanup": 0, "evidence": 1}
    assert manifest["evidence"][0]["name"] == "dump.pcap" and manifest["evidence"][0]["embedded"] is False
    assert gen.file_sha256 == hashlib.sha256(html.encode("utf-8")).hexdigest()
    assert '<meta name="redwire-signature"' not in html
    # each generation is its own report
    assert _build().generate() and _parts(_build().generate())[1]["report_id"] != manifest["report_id"]


def test_signature_covers_the_whole_file(signing_key):
    gen = _build()
    html = gen.generate()
    pub = base64.b64decode(signing_key["public_key"])
    assert gen.manifest["signing_key_id"] == signing_key["key_id"]
    assert report_signing.verify_html(html.encode(), pub) == (True, f"signed by key {signing_key['key_id']}")
    # a change anywhere — markup outside the payload included — breaks it
    for a, b in (("SQLi", "SQLj"), ("<title>", "<title>x")):
        ok, why = report_signing.verify_html(html.replace(a, b, 1).encode(), pub)
        assert not ok and "changed after signing" in why
    other = report_signing.key_id_for(b"\x01" * 32)
    ok, why = report_signing.verify_html(html.encode(), b"\x01" * 32)
    assert not ok and other in why


def test_malformed_key_generates_unsigned(monkeypatch, caplog):
    monkeypatch.setenv("REPORT_SIGNING_KEY", "not-a-key")
    report_signing._signing_key.cache_clear()
    try:
        html = _build().generate()
        assert '<meta name="redwire-signature"' not in html
        assert "REPORT_SIGNING_KEY" in caplog.text
    finally:
        report_signing._signing_key.cache_clear()


def test_viewer_starts_or_explains_why_not(no_signing_key):
    html = _build().generate()
    # the notice is in the static markup and removed by the viewer as it starts
    assert 'id="bootfail"' in html and "changed or damaged" in html
    assert "getElementById('bootfail')" in html


_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "verify_html_report.py"


@pytest.mark.skipif(not _SCRIPT.exists(), reason="scripts/ is not mounted in this environment")
def test_verify_script(signing_key, tmp_path):
    html = _build().generate()
    good, bad = tmp_path / "good.html", tmp_path / "bad.html"
    good.write_text(html, encoding="utf-8")
    bad.write_text(html.replace("SQLi", "SQLj", 1), encoding="utf-8")
    run = lambda *a: subprocess.run([sys.executable, str(_SCRIPT), *a], capture_output=True, text=True,
                                    env={**os.environ, "PYTHONPATH": ""})
    r = run(str(good), "--key", signing_key["public_key"], "--sha256", hashlib.sha256(html.encode()).hexdigest())
    assert r.returncode == 0, r.stdout + r.stderr
    assert "content        OK" in r.stdout and "signature      OK" in r.stdout
    r = run(str(bad), "--key", signing_key["public_key"])
    assert r.returncode == 1 and "FAIL" in r.stdout
