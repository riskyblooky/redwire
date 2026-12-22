"""Regenerate backend/utils/attack_enterprise.json from the frontend's
ATT&CK taxonomy (frontend/src/lib/attack-data.ts), so the reports print the
same technique names and tactics the app shows. No network: run it after
updating attack-data.ts.

    python3 scripts/gen_attack_catalogue.py
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'frontend', 'src', 'lib', 'attack-data.ts')
OUT = os.path.join(ROOT, 'backend', 'utils', 'attack_enterprise.json')


def main():
    with open(SRC, encoding='utf-8') as fh:
        src = fh.read()
    tactics = [{'id': i, 'short': s, 'name': n} for i, s, n in re.findall(
        r"\{ id: '(TA\d{4})',\s*shortName: '([a-z-]+)',\s*name: '([^']+)'", src)]
    techniques = {}
    for tid, name, tac, parent in re.findall(
            r"t\('(T\d{4}(?:\.\d{3})?)', '([^']*)', \[([^\]]*)\](?:, '(T\d{4})')?\)", src):
        techniques[tid] = {'name': name, 'tactics': re.findall(r"'(TA\d{4})'", tac),
                           **({'parent': parent} if parent else {})}
    version = re.search(r'MITRE ATT&CK Enterprise (v\d+)', src).group(1)
    lines = ['{',
             f'"source": {json.dumps(f"MITRE ATT&CK Enterprise {version}, from frontend/src/lib/attack-data.ts")},',
             '"tactics": [',
             ',\n'.join(json.dumps(t, ensure_ascii=False) for t in tactics),
             '],',
             '"techniques": {',
             ',\n'.join(f'{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}' for k, v in techniques.items()),
             '}',
             '}']
    with open(OUT, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    print(f'{len(tactics)} tactics, {len(techniques)} techniques -> {OUT}')


if __name__ == '__main__':
    main()
