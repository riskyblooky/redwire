import { describe, expect, it } from 'vitest';
import { FINDING_STATUSES, FINDING_STATUS_BADGE, FINDING_STATUS_HEX, FINDING_STATUS_LABELS } from '@/lib/finding-status';

// backend/models/finding.py FindingStatus, in order.
const BACKEND = ['OPEN', 'IN_REVIEW', 'VERIFIED', 'REMEDIATED', 'CLOSED'];

describe('finding statuses', () => {
    it('match the backend enum', () => {
        expect(FINDING_STATUSES.map(s => s.value)).toEqual(BACKEND);
    });
    it('every status has a label, badge and chart colour', () => {
        for (const s of BACKEND) {
            expect(FINDING_STATUS_LABELS[s]).toBeTruthy();
            expect(FINDING_STATUS_BADGE[s]).toBeTruthy();
            expect(FINDING_STATUS_HEX[s]).toMatch(/^#[0-9a-f]{6}$/);
        }
        expect(Object.keys(FINDING_STATUS_BADGE).sort()).toEqual([...BACKEND].sort());
    });
});
