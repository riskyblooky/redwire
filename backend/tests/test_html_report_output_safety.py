"""HTML report output safety: author markdown cannot carry script or make
the file contact a remote host, and the file pins its own script with a CSP."""

from __future__ import annotations

import base64
import hashlib
import re

import pytest

from tests.report_factories import _engagement, _finding, _section
from models.report_layout import SectionType
from utils.reports import HTMLReportGenerator
from utils.reports.html_sanitize import EXTERNAL_IMAGE_NOTE, sanitise_html


def _md(text, image_map=None):
    gen = HTMLReportGenerator.__new__(HTMLReportGenerator)
    gen.markdown_image_map = image_map or {}
    gen.storage = None
    return gen._md(text)


# Inside a tag only: the payload left behind as plain text is inert.
_HANDLER = re.compile(r"<[^>]*\son[a-z]+\s*=", re.I)


@pytest.mark.parametrize("evil", [
    "![x](http://a/b.png){: onerror=alert(1) }",
    "*hover*{: onmouseover=alert(1) }",
    '# T {: onmouseover="alert(1)" style="position:fixed;inset:0" }',
    '```{.python onclick="alert(1)"}\nprint(1)\n```',
    "para\n{: onclick=alert(1) }",
])
def test_attribute_lists_cannot_attach_handlers(evil):
    out = _md(evil)
    assert not _HANDLER.search(out), out
    assert not re.search(r"<[^>]*style=", out), out


@pytest.mark.parametrize("link", [
    "[x](javascript:alert(1))",
    "[x](&#106;avascript:alert(1))",
    "[x](&#x6A;avascript:alert(1))",
    "[x](java&#9;script:alert(1))",
    "[x](JaVaScRiPt:alert(1))",
    "[x](vbscript:msgbox(1))",
    "[x](data:text/html;base64,PHNjcmlwdD4=)",
    "[x](\x01javascript:alert(1))",
])
def test_script_schemes_lose_their_href(link):
    out = _md(link)
    assert "href" not in out, out
    assert ">x</a>" in out


def test_safe_links_open_in_a_new_tab_without_referrer():
    out = _md("[site](https://example.com/a?b=1&c=2) and <mailto:a@b.c>")
    assert 'href="https://example.com/a?b=1&amp;c=2"' in out
    assert out.count('target="_blank"') == 2 and out.count('rel="noopener noreferrer"') == 2


def test_remote_images_are_replaced_by_a_note():
    for src in ("https://tracker.example/p.png", "//tracker.example/p.png", "file:///etc/passwd"):
        out = _md(f"before ![pixel]({src}) after")
        assert "<img" not in out and "tracker" not in out, out
        assert EXTERNAL_IMAGE_NOTE in out


def test_embedded_markdown_images_survive(monkeypatch):
    uri = "data:image/png;base64," + base64.b64encode(b"\x89PNG").decode()
    monkeypatch.setattr(HTMLReportGenerator, "_data_uri", lambda self, k, ct=None: uri)
    out = _md("![shot](/api/markdown-images/0123456789abcdef0123)",
              {"0123456789abcdef0123": {"storage_key": "k", "content_type": "image/png"}})
    assert f'src="{uri}"' in out and 'alt="shot"' in out


def test_markdown_structure_is_kept():
    out = _md("| a | b |\n|:-:|---|\n| 1 | 2 |\n\nnote[^1]\n\n[^1]: foot\n\n```python\nx<1\n```")
    assert "<table>" in out and 'style="text-align: center;"' in out
    ref = re.search(r'href="#(fn-\d+-1)"', out)
    assert ref and f'id="{ref.group(1)}"' in out and 'target' not in out.split("footnote-ref")[1][:80]
    assert '<code class="language-python">x&lt;1' in out


def test_sanitiser_drops_unknown_markup_and_ids():
    out = sanitise_html('<p id="lightbox" class="nav">a<script>x()</script><iframe src=x></iframe>'
                        '<!-- c --><svg><circle/></svg>b</p>')
    assert out == "<p>ab</p>"


def test_stored_mime_cannot_break_out_of_the_src():
    class _S3:
        def download_fileobj(self, bucket, key, buf):
            buf.write(b"img")

    gen = HTMLReportGenerator.__new__(HTMLReportGenerator)
    gen.storage = type("St", (), {"s3": _S3(), "bucket_name": "b"})()
    uri = gen._data_uri("k", 'image/png" onerror="alert(1)')
    assert uri.startswith("data:image/png;base64,") and '"' not in uri


def test_report_pins_its_script_with_a_csp():
    eng = _engagement()
    eng.scope, eng.objectives, eng.description = "s", "o", ""
    sec = _section(SectionType.TEXT, "Intro")
    sec.content = "![x](https://a/b.png) [y](&#106;avascript:alert(1))"
    out = HTMLReportGenerator(eng, [sec], [_finding("F", "HIGH")], [], [], None).generate()

    m = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', out)
    assert m and out.index(m.group(0)) < out.index("<script>")
    policy = m.group(1)
    assert "default-src 'none'" in policy and "img-src data:;" in policy
    assert "unsafe-inline" not in policy.split("script-src")[1].split(";")[0]

    body = out[out.index("<script>") + 8:out.index("</script>")]
    digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
    assert f"'sha256-{digest}'" in policy
    assert out.count("<script") == 1
    assert "https://a/b.png" not in out and "avascript" not in out
