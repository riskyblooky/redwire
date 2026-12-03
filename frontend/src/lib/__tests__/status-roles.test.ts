import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { AUTOMATION_KNOWN_VALUES } from '../automation-known-values';
import { canTransition, ENGAGEMENT_ACTIVE, ENGAGEMENT_STATUSES, ENGAGEMENT_UPCOMING } from '../engagement-status';
import { FINDING_FIXED, FINDING_OUTSTANDING, FINDING_RESOLVED, FINDING_STATUSES } from '../finding-status';

// Mirrors backend/tests/test_status_roles.py (the agreed definitions).
describe('status roles', () => {
    it('finding definitions', () => {
        expect([...FINDING_OUTSTANDING].sort()).toEqual(['IN_REVIEW', 'OPEN']);
        expect([...FINDING_RESOLVED]).toEqual(['CLOSED']);
        expect([...FINDING_FIXED]).toEqual(['CLOSED']);
        for (const s of [...FINDING_OUTSTANDING, ...FINDING_RESOLVED]) {
            expect(FINDING_STATUSES.some(o => o.value === s)).toBe(true);
        }
    });

    it('engagement definitions: active, upcoming, and neither', () => {
        expect([...ENGAGEMENT_ACTIVE].sort()).toEqual(['IN_PROGRESS', 'PLANNING', 'REPORTING']);
        expect([...ENGAGEMENT_UPCOMING].sort()).toEqual(['PROPOSED', 'SCOPING']);
        const neither = ENGAGEMENT_STATUSES.map(s => s.value)
            .filter(v => !ENGAGEMENT_ACTIVE.has(v) && !ENGAGEMENT_UPCOMING.has(v));
        expect(neither.sort()).toEqual(['COMPLETED', 'ON_HOLD']);
    });

    it('the transition ladder is unchanged', () => {
        expect(canTransition('PROPOSED', 'IN_PROGRESS')).toBe(true);
        expect(canTransition('IN_PROGRESS', 'SCOPING')).toBe(false);
        expect(canTransition('REPORTING', 'COMPLETED')).toBe(true);
        expect(canTransition('IN_PROGRESS', 'COMPLETED')).toBe(false);
        expect(canTransition('COMPLETED', 'REPORTING')).toBe(false);
        expect(canTransition('ON_HOLD', 'PLANNING')).toBe(true);
    });

    it('automation suggestions include engagement statuses, once each', () => {
        const values = AUTOMATION_KNOWN_VALUES.status.map(v => v.value);
        expect(values).toContain('in_progress');
        expect(values).toContain('verified');
        expect(values).toContain('partially_cleaned');
        expect(new Set(values).size).toBe(values.length);
    });

    it('components compare against roles, not finding/engagement status values', () => {
        // lib/ holds the definitions; elsewhere `=== 'VERIFIED'` and friends
        // should be a role check, so configurable statuses need no hunt.
        // (OPEN / CLOSED are left out: port states use them too.)
        const root = join(__dirname, '..', '..');
        const bad: string[] = [];
        const re = /[!=]==\s*'(IN_REVIEW|VERIFIED|REMEDIATED|PROPOSED|SCOPING|PLANNING|IN_PROGRESS|REPORTING|COMPLETED|ON_HOLD|CANCELLED)'/g;
        const walk = (dir: string) => {
            for (const name of readdirSync(dir)) {
                const p = join(dir, name);
                if (statSync(p).isDirectory()) { if (name !== '__tests__' && name !== 'lib') walk(p); continue; }
                if (!/\.tsx?$/.test(name)) continue;
                const s = readFileSync(p, 'utf8');
                for (const m of s.matchAll(re)) bad.push(`${p.slice(root.length + 1)}: ${m[0]}`);
            }
        };
        walk(root);
        expect(bad).toEqual([]);
    });
});
