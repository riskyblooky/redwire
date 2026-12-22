"""The MITRE ATT&CK Enterprise taxonomy, for the reports: technique names and
the tactics each technique belongs to.

Findings and test cases store technique ids only (``finding_attack_techniques``
/ ``testcase_attack_techniques``); the frontend resolves them with its static
dataset (``frontend/src/lib/attack-data.ts``). ``attack_enterprise.json`` is
generated from that file (``scripts/gen_attack_catalogue.py``), so a report
prints the names the app shows. Local data only: nothing is fetched.

An id the catalogue doesn't know (a newer ATT&CK release, a typo) is printed
as typed, under no tactic.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from typing import Optional

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'attack_enterprise.json')
_ID = re.compile(r'T\d{4}(?:\.\d{3})?')


@lru_cache(maxsize=1)
def _data() -> dict:
    with open(_PATH, encoding='utf-8') as fh:
        return json.load(fh)


def tactics() -> list[dict]:
    """The tactics in kill-chain order: ``{id, short, name}``."""
    return list(_data()['tactics'])


def tactic_name(tactic_id: str) -> str:
    return next((t['name'] for t in _data()['tactics'] if t['id'] == tactic_id), tactic_id)


def normalise(technique_id) -> Optional[str]:
    """``"t1059.001 "`` → ``"T1059.001"``; None for something that isn't a
    technique id."""
    tid = str(technique_id or '').strip().upper()
    return tid if _ID.fullmatch(tid) else None


def technique(technique_id: str) -> Optional[dict]:
    """``{name, tactics, parent?}`` or None when unknown."""
    return _data()['techniques'].get(technique_id)


def technique_name(technique_id: str) -> str:
    """The technique's name; a sub-technique reads "Parent: Sub" as ATT&CK
    writes it. '' when unknown."""
    t = technique(technique_id)
    if not t:
        return ''
    parent = technique(t['parent']) if t.get('parent') else None
    return f"{parent['name']}: {t['name']}" if parent else t['name']


def technique_tactics(technique_id: str) -> list[str]:
    """Tactic ids the technique belongs to (a sub-technique: its own, else
    its parent's). Empty when unknown."""
    t = technique(technique_id)
    if not t:
        return []
    if t.get('tactics'):
        return list(t['tactics'])
    parent = technique(t['parent']) if t.get('parent') else None
    return list(parent['tactics']) if parent else []
