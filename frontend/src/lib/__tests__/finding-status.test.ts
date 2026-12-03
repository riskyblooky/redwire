import { describe, expect, it } from 'vitest';
import { Ban, CheckCircle2, Lock } from 'lucide-react';
import { buildFindingStatuses, DEFAULT_FINDING_STATUSES, DEFAULT_STATUSES } from '@/lib/finding-status';

// backend/utils/status_roles.py FINDING_STATUS_DEFAULTS, in order.
const BACKEND = ['OPEN', 'IN_REVIEW', 'VERIFIED', 'REPORTED', 'REMEDIATED', 'CLOSED', 'RISK_ACCEPTED', 'WITHDRAWN'];

describe('finding statuses', () => {
    it('defaults mirror the backend', () => {
        expect(DEFAULT_FINDING_STATUSES.map(s => s.key)).toEqual(BACKEND);
        for (const s of DEFAULT_FINDING_STATUSES) {
            expect(s.label).toBeTruthy();
            expect(s.color).toMatch(/^#[0-9a-f]{6}$/);
        }
    });

    it('answers role questions', () => {
        const d = DEFAULT_STATUSES;
        expect(d.withRole('outstanding')).toEqual(['OPEN', 'IN_REVIEW']);
        expect(d.withRole('resolved')).toEqual(['CLOSED', 'RISK_ACCEPTED']);
        expect(d.one('fixed')).toBe('CLOSED');
        expect(d.one('remediation_target')).toBe('REMEDIATED');
        expect(d.has('VERIFIED', 'needs_peer_review')).toBe(true);
        expect(d.has('REPORTED', 'evidence_locked')).toBe(true);
        expect(d.has(undefined, 'evidence_locked')).toBe(false);
        expect(d.label('REMEDIATED')).toBe('Fix Pending Retest');
        expect(d.label('GONE')).toBe('GONE');
        expect(d.icon('CLOSED')).toBe(CheckCircle2);
        expect(d.icon('WITHDRAWN')).toBe(Ban);
        expect(d.icon('REPORTED')).toBe(Lock);
    });

    it('orders by sort_order and follows renamed labels', () => {
        const s = buildFindingStatuses([
            { key: 'B', label: 'Second', color: '#111111', sort_order: 2, roles: [], report_group: 'open' },
            { key: 'A', label: 'First', color: '#222222', sort_order: 1, roles: ['initial'], report_group: 'open' },
        ]);
        expect(s.list.map(x => x.key)).toEqual(['A', 'B']);
        expect(s.label('B')).toBe('Second');
        expect(s.badgeStyle('A').color).toBe('#222222');
        expect(s.one('initial')).toBe('A');
    });
});
