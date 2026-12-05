"""Sample scanner output shared by the parser and import tests."""

from __future__ import annotations


NXC_LOG = b"""\
[2026-11-04 10:00:00]> /usr/bin/nxc rdp 10.0.0.0/24 -u admin -p Hunter2! --log nxc.log
2026-11-04 10:00:01 | rdp.py:120 - INFO - RDP         10.0.0.7        3389   WS01             [*] Windows 10 Build 19041 (name:WS01) (domain:lab.local) (nla:False)
2026-11-04 10:00:01 | ssh.py:60 - INFO - SSH         10.0.0.9        22     10.0.0.9         [*] SSH-2.0-OpenSSH_8.9p1 Ubuntu-3ubuntu0.1
"""


def _b(s: str) -> bytes:
    return s.encode("utf-8")


_BURP_XML = """<?xml version="1.0"?>
<issues>
  <issue>
    <name>Cross-site scripting (reflected)</name>
    <host ip="10.0.0.20">https://shop.example.com</host>
    <path>/search</path>
    <location>/search parameter q</location>
    <severity>High</severity>
    <confidence>Certain</confidence>
    <issueBackground>&lt;p&gt;XSS lets an attacker run script.&lt;/p&gt;</issueBackground>
    <issueDetail>The value of the &lt;b&gt;q&lt;/b&gt; parameter is reflected.</issueDetail>
    <remediationBackground>Encode output.</remediationBackground>
    <references>
      <reference><url>https://portswigger.net/xss</url></reference>
    </references>
  </issue>
  <issue>
    <name>Cross-site scripting (reflected)</name>
    <host ip="10.0.0.21">https://api.example.com</host>
    <path>/q</path>
    <severity>High</severity>
  </issue>
  <issue>
    <name>Information disclosure</name>
    <host ip="10.0.0.20">https://shop.example.com</host>
    <severity>Information</severity>
  </issue>
</issues>"""


def _nuclei(*hosts):
    import json
    return "".join(json.dumps({"template-id": "t1", "info": {"name": "Exposed Panel", "severity": "high"},
                               "host": f"http://{h}:8080", "matched-at": f"http://{h}:8080/admin",
                               "ip": h, "type": "http"}) + "\n" for h in hosts).encode()
