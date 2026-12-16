'use client';

/**
 * One engagement row of the Planning Gantt: the name column, the track with
 * its phase segments (drag to move / resize the whole engagement), the
 * conflicting days, and — when expanded with the chevron — one sub-row per
 * phase whose bar drags / resizes that phase alone (kept inside the
 * engagement's dates).
 *
 * Memoised: the page passes stable callbacks (`actions`) and per-row values,
 * so a drag or a selection change re-renders only the rows it touches. The
 * conflict summary is compared by value (the page recomputes it on every
 * drag step).
 */
import { memo, useCallback } from 'react';
import { format, parseISO, differenceInDays, max as dateMax, min as dateMin } from 'date-fns';
import { AlertTriangle, CheckCircle2, ChevronRight, Sparkles, Target } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { UserAvatar } from '@/components/ui/user-avatar';
import { GanttDragTrack } from '@/components/planning/gantt-drag-track';
import { StaffingConflictMarker } from '@/components/planning/staffing-conflict-marker';
import type { Engagement, EngagementPhase } from '@/lib/hooks/use-engagements';
import type { FocusFitMatch } from '@/lib/hooks/use-skills';
import type { ConflictSummary, StaffingConflict } from '@/lib/staffing-conflicts';
import { rangeShift, shiftIso, type DateRange } from '@/lib/gantt-drag';
import { getOverallHealth, getPhaseHealth } from '@/lib/phase-health';
import { ENGAGEMENT_PHASE } from '@/lib/engagement-phase';
import { ENGAGEMENT_PIPELINE, ENGAGEMENT_TERMINAL } from '@/lib/engagement-status';
import { activate } from '@/lib/a11y';
import { cn, pluralize } from '@/lib/utils';

export interface GanttView {
    viewStart: Date;
    viewEnd: Date;
    totalDays: number;
    /** % of the track, or null when today is outside the window. */
    todayPct: number | null;
}

/** A range → left / width in % of the track, clipped to the window. */
export function ganttPosition(view: GanttView, startDate: string | null, endDate: string | null) {
    if (!startDate) return { left: 0, width: 0 };
    const eStart = parseISO(startDate);
    const eEnd = endDate ? parseISO(endDate) : eStart;
    const clampedStart = dateMax([eStart, view.viewStart]);
    const clampedEnd = dateMin([eEnd, view.viewEnd]);
    const leftDays = differenceInDays(clampedStart, view.viewStart);
    const widthDays = Math.max(differenceInDays(clampedEnd, clampedStart), 1);
    return {
        left: Math.max(0, Math.min((leftDays / view.totalDays) * 100, 100)),
        width: Math.max(0.5, Math.min((widthDays / view.totalDays) * 100, 100 - (leftDays / view.totalDays) * 100)),
    };
}

/** The page's handlers; one stable object for every row. */
export interface GanttRowActions {
    select: (eng: Engagement) => void;
    toggleExpanded: (id: string) => void;
    preview: (id: string, range: DateRange | null) => void;
    commit: (eng: Engagement, range: DateRange) => void;
    previewPhase: (engagementId: string, phaseId: string, range: DateRange | null) => void;
    commitPhase: (eng: Engagement, phase: EngagementPhase, range: DateRange) => void;
    conflictsFor: (id: string) => StaffingConflict[];
}

export interface PhasePreview { engagementId: string; phaseId: string; range: DateRange }

interface Props {
    /** The saved engagement. */
    eng: Engagement;
    /** This row's engagement drag preview. */
    preview: DateRange | null;
    /** This row's phase drag preview. */
    phasePreview: PhasePreview | null;
    summary: ConflictSummary | undefined;
    selected: boolean;
    expanded: boolean;
    view: GanttView;
    typeColor: string;
    /** Growth-fit matches for the engagement (managers see everyone's). */
    matches: FocusFitMatch[] | undefined;
    currentUserId: string | undefined;
    isManageRole: boolean;
    canOverrideWorkflow: boolean;
    actions: GanttRowActions;
}

const NO_MATCHES: FocusFitMatch[] = [];

const rangeOf = (e: Engagement): DateRange | null => (e.start_date ? { start: e.start_date, end: e.end_date } : null);
const phaseRange = (p: EngagementPhase): DateRange | null =>
    (p.planned_start && p.planned_end ? { start: p.planned_start, end: p.planned_end } : null);

/** The engagement as drawn: a previewed range moves the bar and a move (not
 *  a resize) carries the phases along; a previewed phase moves that phase. */
function displayed(eng: Engagement, preview: DateRange | null, phasePreview: PhasePreview | null): Engagement {
    let out = eng;
    if (preview) {
        const from = rangeOf(eng);
        const shift = from ? rangeShift(from, preview) : null;
        out = {
            ...eng,
            start_date: preview.start,
            end_date: preview.end,
            phases: shift ? (eng.phases ?? []).map(p => ({
                ...p,
                planned_start: p.planned_start ? shiftIso(p.planned_start, shift) : null,
                planned_end: p.planned_end ? shiftIso(p.planned_end, shift) : null,
            })) : eng.phases,
        };
    }
    if (phasePreview) {
        out = {
            ...out,
            phases: (out.phases ?? []).map(p => p.id !== phasePreview.phaseId ? p
                : { ...p, planned_start: phasePreview.range.start, planned_end: phasePreview.range.end }),
        };
    }
    return out;
}

const PHASE_OPACITY: Record<string, string> = {
    late: 'opacity-90 ring-1 ring-red-500/60',
    completed: 'opacity-30',
    'on-time': 'opacity-70',
    future: 'opacity-40',
};

function PhaseTooltip({ phase, status }: { phase: EngagementPhase; status: string }) {
    const style = ENGAGEMENT_PHASE[phase.phase_name];
    const health = getPhaseHealth(phase, status);
    return (
        <>
            <div className="flex items-center gap-1.5">
                <div className={cn('w-2 h-2 rounded-full', style?.bg)} />
                <span className="font-semibold text-white">{style?.label ?? phase.phase_name}</span>
                {health === 'late' && <Badge variant="outline" className="text-[8px] py-0 border-red-500/40 text-red-400 ml-1">LATE</Badge>}
                {health === 'completed' && <CheckCircle2 className="h-3 w-3 text-green-500 ml-1" />}
            </div>
            {phase.planned_start && phase.planned_end && (
                <div className="text-slate-500 mt-0.5">
                    {format(parseISO(phase.planned_start), 'MMM d')} – {format(parseISO(phase.planned_end), 'MMM d')}
                </div>
            )}
        </>
    );
}

function GanttRowImpl({
    eng: savedEng, preview, phasePreview, summary, selected, expanded, view, typeColor,
    matches = NO_MATCHES, currentUserId, isManageRole, canOverrideWorkflow, actions,
}: Props) {
    const eng = displayed(savedEng, preview, phasePreview);
    const savedRange = rangeOf(savedEng);
    const getPosition = useCallback((s: string | null, e: string | null) => ganttPosition(view, s, e), [view]);
    const isProposed = eng.status === ENGAGEMENT_PIPELINE;
    const phases = eng.phases ?? [];
    const hasPhases = phases.length > 0;
    const datedPhases = phases.filter(p => p.planned_start && p.planned_end && ENGAGEMENT_PHASE[p.phase_name]);
    const health = hasPhases ? getOverallHealth(phases, eng.status) : null;
    const isLate = !!health && health.late > 0;
    const myMatch = matches.find(m => m.user_id === currentUserId);
    const hasTeamFit = isManageRole && matches.length > 0;
    const editable = !!savedRange && (savedEng.status !== ENGAGEMENT_TERMINAL || canOverrideWorkflow);
    const viewEndIso = format(view.viewEnd, "yyyy-MM-dd'T'00:00:00");
    const inView = (iso: string, side: 'start' | 'end') =>
        side === 'start' ? parseISO(iso) >= view.viewStart : parseISO(iso) <= view.viewEnd;

    const todayLine = view.todayPct !== null && (
        <div className="absolute top-0 h-full w-px bg-red-500/40 z-[5]" style={{ left: `${view.todayPct}%` }} />
    );

    return (
        <div>
            <div
                className={cn(
                    'flex items-center gap-3 px-3 py-2.5 transition-colors cursor-pointer group',
                    selected ? 'bg-primary/5 border-l-2 border-l-primary'
                        : isLate ? 'hover:bg-red-500/5 border-l-2 border-l-red-500/50'
                        : 'hover:bg-slate-800/30 border-l-2 border-l-transparent',
                )}
                {...activate(() => actions.select(savedEng))}
            >
                {/* Name column */}
                <div className="w-[200px] shrink-0 min-w-0 flex items-start gap-1">
                    {datedPhases.length > 0 ? (
                        <button
                            type="button"
                            aria-expanded={expanded}
                            aria-label={expanded ? `Hide ${savedEng.name}'s phases` : `Show ${savedEng.name}'s phases`}
                            title={expanded ? 'Hide phases' : 'Show phases (drag each one)'}
                            onClick={e => { e.stopPropagation(); actions.toggleExpanded(savedEng.id); }}
                            className="mt-0.5 shrink-0 rounded text-slate-500 hover:text-white hover:bg-slate-800/60"
                        >
                            <ChevronRight className={cn('h-3.5 w-3.5 transition-transform', expanded && 'rotate-90')} />
                        </button>
                    ) : <span className="w-3.5 shrink-0" aria-hidden />}
                    <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                            {isProposed && <Sparkles className="h-3 w-3 text-teal-400 shrink-0" />}
                            {isLate && <AlertTriangle className="h-3 w-3 text-red-400 shrink-0" />}
                            <StaffingConflictMarker count={summary?.count ?? 0} load={() => actions.conflictsFor(savedEng.id)} />
                            {(myMatch || hasTeamFit) && (
                                <Tooltip>
                                    <TooltipTrigger asChild>
                                        <span className="inline-flex items-center shrink-0" onClick={e => e.stopPropagation()}>
                                            <Target className="h-3 w-3 text-fuchsia-400" />
                                        </span>
                                    </TooltipTrigger>
                                    <TooltipContent side="top" className="bg-slate-800 border-slate-700 text-xs max-w-xs">
                                        {isManageRole ? (
                                            <div className="space-y-1.5">
                                                <div className="font-medium text-fuchsia-300">Growth fit for {matches.length} {pluralize(matches.length, 'team member')}</div>
                                                {matches.slice(0, 5).map(m => (
                                                    <div key={m.user_id} className="flex items-center gap-1.5 text-slate-300">
                                                        <UserAvatar
                                                            user={{ id: m.user_id, username: m.username, full_name: m.full_name ?? undefined, profile_photo: m.profile_photo ?? undefined }}
                                                            className="h-4 w-4 ring-0 shadow-none shrink-0"
                                                        />
                                                        <span><span className="text-white">{m.full_name || m.username}</span>
                                                        <span className="text-slate-500"> — {m.matching_skills.map(s => s.name).join(', ')}</span></span>
                                                    </div>
                                                ))}
                                                {matches.length > 5 && <div className="text-slate-500 italic">+{matches.length - 5} more</div>}
                                            </div>
                                        ) : (
                                            <div>
                                                <div className="font-medium text-fuchsia-300 mb-0.5">Matches your growth focus</div>
                                                <div className="text-slate-300">{myMatch?.matching_skills.map(s => s.name).join(', ')}</div>
                                            </div>
                                        )}
                                    </TooltipContent>
                                </Tooltip>
                            )}
                            <span className="text-sm font-medium text-white truncate">{eng.name}</span>
                        </div>
                        <span className="text-[10px] text-slate-600 truncate block">{eng.client_name}</span>
                        {eng.engagement_type && (
                            <span
                                className="text-[9px] font-medium px-1.5 py-0.5 rounded-full inline-flex items-center gap-1 mt-0.5 w-fit"
                                style={{ backgroundColor: typeColor + '20', color: typeColor }}
                            >
                                <span className="w-1 h-1 rounded-full" style={{ backgroundColor: typeColor }} />
                                {eng.engagement_type}
                            </span>
                        )}
                    </div>
                </div>

                {/* Timeline bar (drag to reschedule) */}
                <GanttDragTrack
                    engagementId={savedEng.id}
                    engagementName={savedEng.name}
                    range={savedRange ?? { start: '', end: null }}
                    preview={preview}
                    editable={editable}
                    totalDays={view.totalDays}
                    getPosition={getPosition}
                    startVisible={!!savedEng.start_date && inView(savedEng.start_date, 'start')}
                    endVisible={!!savedEng.start_date && inView(savedEng.end_date || savedEng.start_date, 'end')}
                    onPreview={r => actions.preview(savedEng.id, r)}
                    onCommit={r => actions.commit(savedEng, r)}
                    className="flex-1 relative h-8 bg-slate-800/20 rounded overflow-hidden border border-slate-800/40"
                >
                    {/* Conflicting days (merged) */}
                    {summary?.spans.map(c => {
                        const cp = getPosition(`${c.start}T00:00:00`, c.end ? `${c.end}T00:00:00` : viewEndIso);
                        return (
                            <div key={c.start} aria-hidden
                                className="pointer-events-none absolute bottom-0 h-1 bg-amber-500/80 z-[6]"
                                style={{ left: `${cp.left}%`, width: `${cp.width}%`, minWidth: '2px' }} />
                        );
                    })}
                    {todayLine}

                    {hasPhases ? (
                        phases.map(phase => {
                            if (!phase.planned_start || !phase.planned_end) return null;
                            const style = ENGAGEMENT_PHASE[phase.phase_name];
                            if (!style) return null;
                            const pos = getPosition(phase.planned_start, phase.planned_end);
                            return (
                                <Tooltip key={phase.id}>
                                    <TooltipTrigger asChild>
                                        <div
                                            className={cn('absolute top-1 bottom-1 rounded-sm transition-opacity hover:opacity-100', style.bg,
                                                PHASE_OPACITY[getPhaseHealth(phase, eng.status)])}
                                            style={{ left: `${pos.left}%`, width: `${pos.width}%`, minWidth: '2px' }}
                                        />
                                    </TooltipTrigger>
                                    <TooltipContent side="top" className="bg-slate-800 border-slate-700 text-xs">
                                        <PhaseTooltip phase={phase} status={eng.status} />
                                    </TooltipContent>
                                </Tooltip>
                            );
                        })
                    ) : (() => {
                        // Proposed (no phases yet): one dashed bar.
                        const pos = getPosition(eng.start_date, eng.end_date);
                        return (
                            <Tooltip>
                                <TooltipTrigger asChild>
                                    <div
                                        className="absolute top-1 bottom-1 rounded-sm bg-teal-500 opacity-50 border border-dashed border-teal-400/60 hover:opacity-80 transition-opacity"
                                        style={{ left: `${pos.left}%`, width: `${pos.width}%`, minWidth: '4px' }}
                                    />
                                </TooltipTrigger>
                                <TooltipContent side="top" className="bg-slate-800 border-slate-700 text-xs">
                                    <p className="font-semibold text-white">{eng.name}</p>
                                    <p className="text-teal-400 text-[9px]">Proposed — no phases yet</p>
                                </TooltipContent>
                            </Tooltip>
                        );
                    })()}
                </GanttDragTrack>
            </div>

            {/* Phase sub-rows: each phase drags / resizes on its own. */}
            {expanded && datedPhases.map(phase => {
                const style = ENGAGEMENT_PHASE[phase.phase_name];
                const savedPhase = savedEng.phases.find(p => p.id === phase.id) ?? phase;
                const saved = phaseRange(savedPhase);
                // While the engagement itself is previewed the phases follow it; no phase drag then.
                const ownPreview = phasePreview?.phaseId === phase.id ? phasePreview.range : null;
                const label = style?.label ?? phase.phase_name;
                const pos = getPosition(phase.planned_start, phase.planned_end);
                return (
                    <div key={phase.id}
                        className={cn('flex items-center gap-3 px-3 py-1 border-l-2 bg-slate-950/30',
                            selected ? 'border-l-primary' : 'border-l-transparent')}
                        {...activate(() => actions.select(savedEng))}
                    >
                        <div className="w-[200px] shrink-0 min-w-0 pl-5 flex items-center gap-1.5">
                            <span className={cn('h-2 w-2 rounded-full shrink-0', style?.bg)} />
                            <span className="text-xs text-slate-300 truncate">{label}</span>
                            <span className="ml-auto text-[10px] text-slate-500 whitespace-nowrap">
                                {format(parseISO(phase.planned_start!), 'MMM d')} – {format(parseISO(phase.planned_end!), 'MMM d')}
                            </span>
                        </div>
                        <GanttDragTrack
                            engagementId={savedEng.id}
                            engagementName={`${savedEng.name}: ${label} phase`}
                            range={saved ?? { start: phase.planned_start!, end: phase.planned_end }}
                            preview={ownPreview}
                            editable={editable && !!saved && !preview}
                            bounds={savedRange}
                            totalDays={view.totalDays}
                            getPosition={getPosition}
                            startVisible={inView(savedPhase.planned_start!, 'start')}
                            endVisible={inView(savedPhase.planned_end!, 'end')}
                            onPreview={r => actions.previewPhase(savedEng.id, phase.id, r)}
                            onCommit={r => actions.commitPhase(savedEng, savedPhase, r)}
                            className="flex-1 relative h-6 bg-slate-800/10 rounded overflow-hidden border border-slate-800/30"
                        >
                            {todayLine}
                            <Tooltip>
                                <TooltipTrigger asChild>
                                    <div
                                        className={cn('absolute top-1 bottom-1 rounded-sm transition-opacity hover:opacity-100', style?.bg,
                                            PHASE_OPACITY[getPhaseHealth(phase, eng.status)])}
                                        style={{ left: `${pos.left}%`, width: `${pos.width}%`, minWidth: '2px' }}
                                    />
                                </TooltipTrigger>
                                <TooltipContent side="top" className="bg-slate-800 border-slate-700 text-xs">
                                    <PhaseTooltip phase={phase} status={eng.status} />
                                </TooltipContent>
                            </Tooltip>
                        </GanttDragTrack>
                    </div>
                );
            })}
        </div>
    );
}

function sameSummary(a: ConflictSummary | undefined, b: ConflictSummary | undefined) {
    if (a === b) return true;
    if (!a || !b || a.count !== b.count || a.spans.length !== b.spans.length) return false;
    return a.spans.every((s, i) => s.start === b.spans[i].start && s.end === b.spans[i].end);
}

/** Shallow, except the conflict summary (recomputed on each drag step) by value. */
export const GanttRow = memo(GanttRowImpl, (prev, next) => {
    for (const k of Object.keys(next) as (keyof Props)[]) {
        if (k === 'summary') continue;
        if (prev[k] !== next[k]) return false;
    }
    return sameSummary(prev.summary, next.summary);
});
