/**
 * Planning Gantt phase health: whether a phase is done, on time, late or
 * still ahead, from the engagement's status and the phase's planned end.
 */
import { isAfter, parseISO } from 'date-fns';
import { STATUS_PHASE_INDEX } from './engagement-status';
import type { EngagementPhase } from './hooks/use-engagements';

export type PhaseHealth = 'on-time' | 'late' | 'completed' | 'future';

export function getPhaseHealth(phase: EngagementPhase, engagementStatus: string): PhaseHealth {
    const phaseIdx = STATUS_PHASE_INDEX[phase.phase_name] ?? -1;
    const statusIdx = STATUS_PHASE_INDEX[engagementStatus] ?? -1;

    // The engagement has progressed past this phase.
    if (statusIdx > phaseIdx) return 'completed';
    // No planned end: can't tell.
    if (!phase.planned_end) return 'future';
    // In or before this phase and past its end date.
    if (statusIdx <= phaseIdx && isAfter(new Date(), parseISO(phase.planned_end))) return 'late';
    // The status hasn't reached this phase yet.
    if (statusIdx < phaseIdx) return 'future';
    return 'on-time';
}

export function getOverallHealth(phases: EngagementPhase[], status: string): { late: number; onTime: number; completed: number } {
    let late = 0, onTime = 0, completed = 0;
    for (const p of phases) {
        const h = getPhaseHealth(p, status);
        if (h === 'late') late++;
        else if (h === 'on-time') onTime++;
        else if (h === 'completed') completed++;
    }
    return { late, onTime, completed };
}
