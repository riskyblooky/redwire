import { CLEANUP_STATUSES } from './cleanup-status';
import { ENGAGEMENT_STATUSES } from './engagement-status';
import { useMemo } from 'react';
import { DEFAULT_STATUSES, type FindingStatuses } from './finding-status';
import { useFindingStatuses } from './hooks/use-finding-statuses';
import { DEFAULT_DETECTION, type DetectionResults } from './detection-result';
import { useDetectionResults } from './hooks/use-detection-results';

/**
 * Value dropdowns shared by the org and personal automation-rule editors.
 * Backend enum values are lowercase (see backend/routers/automations.py's
 * ConditionSchema + the router-side condition evaluator). Keep in sync
 * with those enums when adding fields — the personal editor also relies
 * on this map for its condition value dropdown.
 */
export type KnownValues = Record<string, { label: string; value: string }[]>;

/** The value lists, with the configured finding statuses and detection results. */
export function automationKnownValues(findingStatuses: FindingStatuses, detection: DetectionResults = DEFAULT_DETECTION): KnownValues {
    return {
        severity: [
            { label: 'Critical', value: 'critical' },
            { label: 'High', value: 'high' },
            { label: 'Medium', value: 'medium' },
            { label: 'Low', value: 'low' },
            { label: 'Info', value: 'info' },
        ],
        // Finding, engagement and cleanup statuses (the status_changed triggers'
        // `status` field), lowercase like the condition evaluator compares.
        status: [...findingStatuses.list.map(s => ({ value: s.key, label: s.label })), ...ENGAGEMENT_STATUSES, ...CLEANUP_STATUSES]
            .filter((st, i, all) => all.findIndex(o => o.value === st.value) === i)
            .map(st => ({ label: st.label, value: st.value.toLowerCase() })),
        // Test case detection (the field on test case create / update events).
        detection_result: detection.list.map(r => ({ label: r.label, value: r.key.toLowerCase() })),
        resource_type: [
            { label: 'Finding', value: 'finding' },
            { label: 'Engagement', value: 'engagement' },
            { label: 'Asset', value: 'asset' },
            { label: 'Test Case', value: 'testcase' },
            { label: 'Evidence', value: 'evidence' },
            { label: 'Note', value: 'note' },
            { label: 'Comment', value: 'comment' },
            { label: 'Vault', value: 'vault_item' },
            { label: 'Cleanup', value: 'cleanup_artifact' },
        ],
        // Phase Overdue: the late phase, or ENGAGEMENT when it fell back to the end date.
        phase: [
            { label: 'Scoping', value: 'scoping' },
            { label: 'Planning', value: 'planning' },
            { label: 'In Progress', value: 'in_progress' },
            { label: 'Reporting', value: 'reporting' },
            { label: 'Engagement (no dated phases)', value: 'engagement' },
        ],
        asset_type: [
            { label: 'IP Address', value: 'ip_address' },
            { label: 'Domain', value: 'domain' },
            { label: 'URL', value: 'url' },
            { label: 'Application', value: 'application' },
            { label: 'Server', value: 'server' },
            { label: 'Network', value: 'network' },
            { label: 'Other', value: 'other' },
        ],
    };
}

/** The built-in lists (before the configured statuses load; tests). */
export const AUTOMATION_KNOWN_VALUES: KnownValues = automationKnownValues(DEFAULT_STATUSES);

export function useAutomationKnownValues(): KnownValues {
    const statuses = useFindingStatuses();
    const detection = useDetectionResults();
    return useMemo(() => automationKnownValues(statuses, detection), [statuses, detection]);
}
