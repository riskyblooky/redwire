import { describe, expect, it } from 'vitest';
import { buildDetectionResults, DEFAULT_DETECTION, DEFAULT_DETECTION_RESULTS } from '@/lib/detection-result';
import { automationKnownValues } from '@/lib/automation-known-values';
import { DEFAULT_STATUSES } from '@/lib/finding-status';

describe('detection results', () => {
    it('defaults mirror the backend', () => {
        // backend/utils/status_roles.py DETECTION_RESULT_DEFAULTS, in order.
        expect(DEFAULT_DETECTION_RESULTS.map(r => [r.key, r.outcome])).toEqual([
            ['DETECTED', 'detected'], ['PARTIAL', 'partial'], ['NOT_DETECTED', 'missed'], ['NOT_ASSESSED', 'not_assessed'],
        ]);
    });

    it('treats a missing or unknown key as not assessed', () => {
        expect(DEFAULT_DETECTION.label(undefined)).toBe('Not Assessed');
        expect(DEFAULT_DETECTION.outcome('GONE')).toBe('not_assessed');
        expect(DEFAULT_DETECTION.label('GONE')).toBe('GONE');
    });

    it('orders by sort_order and follows renames', () => {
        const r = buildDetectionResults([
            { key: 'B', label: 'Second', color: '#111111', sort_order: 2, outcome: 'missed' },
            { key: 'A', label: 'Caught', color: '#222222', sort_order: 1, outcome: 'detected' },
        ]);
        expect(r.list.map(x => x.key)).toEqual(['A', 'B']);
        expect(r.label('A')).toBe('Caught');
        expect(r.badgeStyle('B').color).toBe('#111111');
    });

    it('feeds the automation condition values (lowercase keys)', () => {
        const v = automationKnownValues(DEFAULT_STATUSES, DEFAULT_DETECTION);
        expect(v.detection_result.map(x => x.value)).toEqual(['detected', 'partial', 'not_detected', 'not_assessed']);
    });
});
