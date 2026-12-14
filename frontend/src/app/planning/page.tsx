/**
 * planning/page.tsx — Engagement Planning & Scheduling Page
 *
 * Gantt-chart-based planning view for scheduling and tracking engagements.
 * Two tabs:
 *
 * **Timeline tab**
 *  - 3-month sliding Gantt chart with month / week header markers, a
 *    red "today" line, and engagement type filter chips.
 *  - Each engagement row shows name, client, type badge, and a
 *    multi-segment phase bar (Scoping → Planning → In Progress →
 *    Reporting). Proposed engagements render a single dashed bar.
 *  - Phase health indicators: completed (faded), on-time (green badge),
 *    late (red ring + ⚠ icon) based on current status vs. planned dates.
 *  - Inspector sidebar: status badge, date range, team badges, and an
 *    editable phase breakdown with inline date inputs and Save/Cancel.
 *  - Metrics strip: Proposed, Upcoming, Active, Behind Schedule.
 *  - Promote (PROPOSED → PLANNING), Edit, and Delete actions with
 *    confirmation dialogs.
 *
 * **Scheduling tab**
 *  - Delegated to `<SchedulingAssistant>` component.
 *
 * Helpers: `getPhaseHealth`, `getOverallHealth`, `getPosition` (bar
 * positioning), phase and status colour maps.
 */
'use client';

import { Tabs } from '@/components/ui/tabs';
import { SubTabsList, SubTabsTrigger } from '@/components/ui/sub-tabs';
import { useState, useMemo, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
    Dialog,
    DialogContent,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import {
    Tooltip,
    TooltipContent,
    TooltipProvider,
    TooltipTrigger,
} from '@/components/ui/tooltip';
import {
    Popover,
    PopoverContent,
    PopoverTrigger,
} from '@/components/ui/popover';
import { UserAvatar } from '@/components/ui/user-avatar';
import {
    Command,
    CommandEmpty,
    CommandGroup,
    CommandInput,
    CommandItem,
    CommandList,
} from '@/components/ui/command';
import { ChevronLeft, ChevronRight, Plus, Target, Clock, GanttChart, Users, CalendarDays, Sparkles, MoreVertical, Pencil, Trash2, Play, AlertTriangle, CheckCircle2, Mail, Check, ChevronsUpDown, UserX, CalendarClock } from 'lucide-react';
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
    useAllEngagementsIncludingProposed,
    useProposedEngagements,
    useCreateEngagement,
    useUpdateEngagement,
    useDeleteEngagement,
    useUpdateEngagementPhases,
    useRescheduleEngagement,
} from '@/lib/hooks/use-engagements';
import type { AssignedUser, Engagement, EngagementPhase } from '@/lib/hooks/use-engagements';
import { useEngagementTypes } from '@/lib/hooks/use-engagement-types';
import { useClients } from '@/lib/hooks/use-clients';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { toast } from 'sonner';
import { cn, pluralize } from '@/lib/utils';
import {
    format, startOfMonth, endOfMonth, addMonths, subMonths,
    parseISO, differenceInDays, eachWeekOfInterval, addDays,
    max as dateMax, min as dateMin,
    isAfter, startOfDay, endOfDay, startOfWeek, endOfWeek,
    eachDayOfInterval, isSameMonth, isSameDay, isToday,
} from 'date-fns';

import { SchedulingAssistant } from '@/components/calendar/scheduling-assistant';
import { useAuthStore } from '@/stores/auth-store';
import { useFocusFit } from '@/lib/hooks/use-skills';
import { useGlobalPermission, usePermission } from '@/lib/hooks/use-permissions';
import { useTeamAvailability } from '@/lib/hooks/use-calendar';
import { computeStaffingConflicts, type ConflictOoo } from '@/lib/staffing-conflicts';
import { rangeShift, sameRange, shiftIso, type DateRange } from '@/lib/gantt-drag';
import { GanttDragTrack, formatRange } from '@/components/planning/gantt-drag-track';
import { StaffingConflictMarker } from '@/components/planning/staffing-conflict-marker';
import { RescheduleDialog } from '@/components/planning/reschedule-dialog';
import { STATUS_PHASE_INDEX, ENGAGEMENT_STATUS_LABELS, ENGAGEMENT_STATUS_BADGE, ENGAGEMENT_TERMINAL, ENGAGEMENT_ACTIVE, ENGAGEMENT_UPCOMING, ENGAGEMENT_PIPELINE, ENGAGEMENT_APPROVED_TO } from '@/lib/engagement-status';
import { Spinner } from '@/components/ui/spinner';
import { track } from '@/lib/usage-features';
import { activate } from '@/lib/a11y';
import { ENGAGEMENT_PHASE } from '@/lib/engagement-phase';


// Status-to-phase index mapping for on-time/late calculation


type TabType = 'timeline' | 'scheduling';

// ── Helpers ────────────────────────────────────────────────────
function getPhaseHealth(phase: EngagementPhase, engagementStatus: string): 'on-time' | 'late' | 'completed' | 'future' {
    const now = new Date();
    const phaseIdx = STATUS_PHASE_INDEX[phase.phase_name] ?? -1;
    const statusIdx = STATUS_PHASE_INDEX[engagementStatus] ?? -1;

    // If the engagement has progressed past this phase, it's completed
    if (statusIdx > phaseIdx) return 'completed';

    // If no planned end, can't determine
    if (!phase.planned_end) return 'future';

    const plannedEnd = parseISO(phase.planned_end);

    // If we're currently in or before this phase and past its end date → late
    if (statusIdx <= phaseIdx && isAfter(now, plannedEnd)) return 'late';

    // If the status hasn't reached this phase yet → future
    if (statusIdx < phaseIdx) return 'future';

    return 'on-time';
}

function getOverallHealth(phases: EngagementPhase[], status: string): { late: number; onTime: number; completed: number } {
    let late = 0, onTime = 0, completed = 0;
    for (const p of phases) {
        const h = getPhaseHealth(p, status);
        if (h === 'late') late++;
        else if (h === 'on-time') onTime++;
        else if (h === 'completed') completed++;
    }
    return { late, onTime, completed };
}

export default function PlanningPage() {
    const router = useRouter();
    const { user: currentUser } = useAuthStore();
    const [currentMonth, setCurrentMonth] = useState(new Date());
    const [activeTab, setActiveTab] = useState<TabType>('timeline');
    const [pickedEngagement, setSelectedEngagement] = useState<Engagement | null>(null);
    const [createDialogOpen, setCreateDialogOpen] = useState(false);
    const [filterUserIds, setFilterUserIds] = useState<string[]>([]);
    const [filterTypes, setFilterTypes] = useState<string[]>([]);
    const [growthFitOnly, setGrowthFitOnly] = useState(false);
    const [editingPhases, setEditingPhases] = useState<Record<string, { start: string; end: string }>>({});
    const [inspectorEmailsCopied, setInspectorEmailsCopied] = useState(false);
    const [timelineView, setTimelineView] = useState<'gantt' | 'calendar'>('gantt');
    const [customRange, setCustomRange] = useState<{ start: string; end: string } | null>(null);
    // Which calendar day's "+N more" popover is open (one at a time), keyed by
    // "<monthIndex>-<dayIndex>" so spillover days shared between two grids don't collide.
    const [popoverDayKey, setPopoverDayKey] = useState<string | null>(null);
    const [engPickerOpen, setEngPickerOpen] = useState(false);
    const [conflictsOnly, setConflictsOnly] = useState(false);
    // The range being dragged / nudged on the Gantt (not yet saved).
    const [dragPreview, setDragPreview] = useState<{ id: string; range: DateRange } | null>(null);
    const [rescheduleOpen, setRescheduleOpen] = useState(false);

    const { data: allEngagements = [], isLoading } = useAllEngagementsIncludingProposed();
    // The inspector follows the live row (a reschedule changes its dates).
    const selectedEngagement = useMemo(
        () => (pickedEngagement && allEngagements.find(e => e.id === pickedEngagement.id)) || pickedEngagement,
        [pickedEngagement, allEngagements],
    );

    // Jump the timeline/calendar to an engagement and select it: clear any
    // custom range and center the default window on the engagement's start month.
    const snapToEngagement = (e: Engagement) => {
        setSelectedEngagement(e);
        if (e.start_date) {
            setCustomRange(null);
            setCurrentMonth(startOfMonth(parseISO(e.start_date)));
        }
        setEngPickerOpen(false);
    };

    const handleCopyInspectorEmails = async () => {
        const users = selectedEngagement?.assigned_users ?? [];
        const emails = users.map((u) => u.email).filter(Boolean);
        if (emails.length === 0) return;
        await navigator.clipboard.writeText(emails.join(', '));
        toast.success(`${emails.length} ${pluralize(emails.length, 'email')} copied to clipboard`);
        setInspectorEmailsCopied(true);
        setTimeout(() => setInspectorEmailsCopied(false), 1500);
    };

    // Group the selected engagement's team by their engagement role (from
    // assignment_details), so the inspector shows Leads / Operators / etc.
    // rather than one flat list. Leads sort first, "Unassigned" last.
    const teamByRole = useMemo(() => {
        const users = selectedEngagement?.assigned_users ?? [];
        if (users.length === 0) return [] as { role: string; members: AssignedUser[] }[];
        const roleByUser: Record<string, string> = {};
        (selectedEngagement?.assignment_details ?? []).forEach((a) => {
            if (a?.role?.name) roleByUser[a.user_id] = a.role.name;
        });
        const groups: Record<string, AssignedUser[]> = {};
        users.forEach((u) => {
            const role = roleByUser[u.id] || 'Unassigned role';
            (groups[role] ??= []).push(u);
        });
        return Object.entries(groups)
            .map(([role, members]) => ({ role, members }))
            .sort((a, b) => {
                const rank = (r: string) =>
                    r === 'Unassigned role' ? 2 : /lead/i.test(r) ? 0 : 1;
                return rank(a.role) - rank(b.role) || a.role.localeCompare(b.role);
            });
    }, [selectedEngagement]);

    // Data hooks
    const { data: proposedEngagements = [] } = useProposedEngagements();
    const { data: engagementTypes = [] } = useEngagementTypes();
    const { data: clients = [] } = useClients();
    const { data: focusFit = [] } = useFocusFit();
    // The permission the focus-fit endpoint uses to return every user's matches.
    const isManageRole = useGlobalPermission('view_all_skill_profiles');

    // Map: engagement_id -> matches (scoped to current user for operators, all users for managers)
    const focusFitByEngagement = useMemo(() => {
        const map = new Map<string, typeof focusFit[number]['matches']>();
        for (const item of focusFit) {
            map.set(item.engagement_id, item.matches);
        }
        return map;
    }, [focusFit]);

    // For operators: which engagements are growth fits for ME?
    const myFocusEngagementIds = useMemo(() => {
        if (!currentUser?.id) return new Set<string>();
        const ids = new Set<string>();
        for (const item of focusFit) {
            if (item.matches.some(m => m.user_id === currentUser.id)) {
                ids.add(item.engagement_id);
            }
        }
        return ids;
    }, [focusFit, currentUser?.id]);

    // Count of forward-looking growth fits (PROPOSED + PLANNING + ACTIVE)
    const growthFitCount = useMemo(() => {
        if (isManageRole) {
            return focusFit.filter(item => {
                const eng = allEngagements.find(e => e.id === item.engagement_id);
                return eng && eng.status !== ENGAGEMENT_TERMINAL;
            }).length;
        }
        return allEngagements.filter(e =>
            myFocusEngagementIds.has(e.id) && e.status !== ENGAGEMENT_TERMINAL
        ).length;
    }, [focusFit, allEngagements, myFocusEngagementIds, isManageRole]);
    const createEngagement = useCreateEngagement();
    const updateEngagement = useUpdateEngagement();
    const deleteEngagement = useDeleteEngagement();
    const updatePhases = useUpdateEngagementPhases();
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // View window: a custom From→To range when set, otherwise a per-view
    // default centered on the current month — Calendar shows one month, Gantt
    // shows a 3-month sliding window. Everything downstream (bar positions,
    // month/week markers, the engagement filter) derives from this window.
    const { viewStart, viewEnd } = useMemo(() => {
        // Calendar always shows a single month (navigated with the stepper); a
        // custom range there acts as an engagement filter, not as extra grids.
        if (timelineView === 'calendar') {
            return { viewStart: startOfMonth(currentMonth), viewEnd: endOfMonth(currentMonth) };
        }
        if (customRange?.start && customRange?.end) {
            const s = parseISO(customRange.start);
            const e = parseISO(customRange.end);
            return { viewStart: startOfDay(s), viewEnd: endOfDay(isAfter(s, e) ? s : e) };
        }
        return { viewStart: startOfMonth(subMonths(currentMonth, 1)), viewEnd: endOfMonth(addMonths(currentMonth, 1)) };
    }, [customRange, timelineView, currentMonth]);

    // In Calendar view, snap the visible month to the start of a chosen range
    // so the single grid lands on the relevant content instead of multiplying.
    useEffect(() => {
        if (timelineView === 'calendar' && customRange?.start) {
            setCurrentMonth(startOfMonth(parseISO(customRange.start)));
        }
    }, [timelineView, customRange?.start]);
    const totalDays = Math.max(differenceInDays(viewEnd, viewStart), 1);

    // ── Staffing conflicts ─────────────────────────────────────
    // OOO comes from team availability (calendar_view); without it only
    // double bookings are checked.
    const canViewCalendar = useGlobalPermission('calendar_view');
    const canOverrideWorkflow = useGlobalPermission('override_engagement_workflow');
    const { data: availability = [] } = useTeamAvailability(viewStart, viewEnd, canViewCalendar);
    const oooBlocks = useMemo<ConflictOoo[]>(() => availability.flatMap(m =>
        (m.ooo_events ?? []).map(o => ({ id: o.id, user_id: m.user.id, title: o.title, start_time: o.start_time, end_time: o.end_time }))),
    [availability]);
    // Every engagement the timeline can show, with the drag preview swapped
    // in so conflicts recompute while dragging.
    const conflicts = useMemo(() => computeStaffingConflicts(
        allEngagements.map(e => {
            const r = dragPreview?.id === e.id ? dragPreview.range : null;
            return {
                id: e.id, name: e.name, status: e.status,
                start_date: r ? r.start : e.start_date,
                end_date: r ? r.end : e.end_date,
                assignees: (e.assigned_users ?? []).map(u => ({ id: u.id, name: u.full_name || u.username })),
            };
        }),
        oooBlocks,
        { start: format(viewStart, 'yyyy-MM-dd'), end: format(viewEnd, 'yyyy-MM-dd') },
    ), [allEngagements, dragPreview, oooBlocks, viewStart, viewEnd]);

    // Week markers for the timeline header
    const weekMarkers = useMemo(() => {
        return eachWeekOfInterval({ start: viewStart, end: viewEnd }, { weekStartsOn: 1 });
    }, [viewStart, viewEnd]);

    // Month labels for the header
    const monthLabels = useMemo(() => {
        const labels: { label: string; month: Date; left: number; width: number }[] = [];
        let cursor = viewStart;
        while (cursor < viewEnd) {
            const mStart = dateMax([startOfMonth(cursor), viewStart]);
            const mEnd = dateMin([endOfMonth(cursor), viewEnd]);
            const leftDays = differenceInDays(mStart, viewStart);
            const widthDays = differenceInDays(mEnd, mStart) + 1;
            labels.push({
                label: format(cursor, 'MMMM yyyy'),
                month: startOfMonth(cursor),
                left: (leftDays / totalDays) * 100,
                // Clamped: totalDays counts whole days between the edges, so
                // the last month's inclusive day count overshoots by one.
                width: Math.min((widthDays / totalDays) * 100, 100 - (leftDays / totalDays) * 100),
            });
            cursor = addMonths(startOfMonth(cursor), 1);
        }
        return labels;
    }, [viewStart, viewEnd, totalDays]);

    // Sort engagements: proposed first, then by start date
    const sortedEngagements = useMemo(() => {
        return [...allEngagements]
            .filter(e => {
                if (!e.start_date) return false;
                const start = parseISO(e.start_date);
                const end = e.end_date ? parseISO(e.end_date) : start;
                return start <= viewEnd && end >= viewStart;
            })
            .sort((a, b) => {
                if (a.status === ENGAGEMENT_PIPELINE && b.status !== ENGAGEMENT_PIPELINE) return -1;
                if (a.status !== ENGAGEMENT_PIPELINE && b.status === ENGAGEMENT_PIPELINE) return 1;
                return new Date(a.start_date!).getTime() - new Date(b.start_date!).getTime();  // undated rows filtered above
            });
    }, [allEngagements, viewStart, viewEnd]);

    // Build a lookup map: type name -> EngagementType (for color, etc.)
    const typeMap = useMemo(() => {
        const m: Record<string, { name: string; color: string }> = {};
        for (const t of engagementTypes) {
            m[t.name] = { name: t.name, color: t.color };
        }
        return m;
    }, [engagementTypes]);

    // Unique engagement types present in the current view
    const visibleTypes = useMemo(() => {
        const types = new Set<string>();
        for (const e of sortedEngagements) {
            if (e.engagement_type) types.add(e.engagement_type);
        }
        return Array.from(types).sort();
    }, [sortedEngagements]);

    // Filter by engagement type
    const filteredEngagements = useMemo(() => {
        let rows = sortedEngagements;
        if (filterTypes.length > 0) {
            rows = rows.filter(e => filterTypes.includes(e.engagement_type));
        }
        if (conflictsOnly) {
            // The row being dragged stays put even if it drags out of conflict.
            rows = rows.filter(e => conflicts.byEngagement.has(e.id) || e.id === dragPreview?.id);
        }
        if (growthFitOnly) {
            if (isManageRole) {
                rows = rows.filter(e => focusFitByEngagement.has(e.id));
            } else {
                rows = rows.filter(e => myFocusEngagementIds.has(e.id));
            }
        }
        // Custom range narrows the set to engagements overlapping it (applies in
        // both views; in Gantt the range is also the window, so it's a no-op there).
        if (customRange?.start && customRange?.end) {
            const rs = +startOfDay(parseISO(customRange.start));
            const re = +startOfDay(parseISO(customRange.end));
            rows = rows.filter(e => {
                if (!e.start_date) return false;
                const s = +startOfDay(parseISO(e.start_date));
                const en = +startOfDay(parseISO(e.end_date || e.start_date));
                return s <= re && en >= rs;
            });
        }
        return rows;
    }, [sortedEngagements, filterTypes, growthFitOnly, isManageRole, focusFitByEngagement, myFocusEngagementIds, customRange, conflictsOnly, conflicts, dragPreview?.id]);

    // Engagements in view with at least one conflict (the header count).
    const conflictedInView = useMemo(
        () => sortedEngagements.filter(e => conflicts.byEngagement.has(e.id)).length,
        [sortedEngagements, conflicts],
    );

    const toggleTypeFilter = (type: string) => {
        setFilterTypes(prev =>
            prev.includes(type) ? prev.filter(t => t !== type) : [...prev, type]
        );
    };

    // Metrics
    const metrics = useMemo(() => {
        let lateCount = 0;
        for (const e of allEngagements) {
            if (e.phases?.length > 0) {
                const h = getOverallHealth(e.phases, e.status);
                if (h.late > 0) lateCount++;
            }
        }
        return {
            proposed: proposedEngagements.length,
            active: allEngagements.filter(e => ENGAGEMENT_ACTIVE.has(e.status)).length,
            upcoming: allEngagements.filter(e => ENGAGEMENT_UPCOMING.has(e.status) && e.status !== ENGAGEMENT_PIPELINE).length,
            late: lateCount,
        };
    }, [allEngagements, proposedEngagements]);

    // ── Create form state ──────────────────────────────────────
    const [newEngagement, setNewEngagement] = useState({
        name: '', client_name: '', client_id: '', engagement_type: '',
        start_date: format(new Date(), 'yyyy-MM-dd'),
        end_date: format(addMonths(new Date(), 1), 'yyyy-MM-dd'),
        description: '',
    });

    const handleCreate = async (e: React.FormEvent) => {
        e.preventDefault();
        try {
            const result = await createEngagement.mutateAsync({
                ...newEngagement,
                client_id: newEngagement.client_id || undefined,
                status: ENGAGEMENT_PIPELINE,
                start_date: newEngagement.start_date ? new Date(newEngagement.start_date).toISOString() : undefined,
                end_date: newEngagement.end_date ? new Date(newEngagement.end_date).toISOString() : undefined,
            });
            toast.success('Proposed engagement created');
            setCreateDialogOpen(false);
            setNewEngagement({
                name: '', client_name: '', client_id: '', engagement_type: '',
                start_date: format(new Date(), 'yyyy-MM-dd'),
                end_date: format(addMonths(new Date(), 1), 'yyyy-MM-dd'),
                description: '',
            });
            setSelectedEngagement(result);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to create proposed engagement'));
        }
    };

    const handlePromote = async (id: string) => {
        try {
            await updateEngagement.mutateAsync({ id, status: ENGAGEMENT_APPROVED_TO });
            toast.success('Engagement promoted to Planning — phases auto-created');
            setSelectedEngagement(null);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to promote engagement'));
        }
    };

    const handleDelete = async (id: string) => {
        const confirmed = await confirm({
            title: 'Delete Proposed Engagement',
            description: 'Are you sure? This cannot be undone.',
        });
        if (!confirmed) return;
        try {
            await deleteEngagement.mutateAsync(id);
            toast.success('Engagement deleted');
            if (selectedEngagement?.id === id) setSelectedEngagement(null);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to delete engagement'));
        }
    };

    const handleSavePhases = async (engId: string, phases: EngagementPhase[]) => {
        try {
            const updates = phases.map(p => ({
                id: p.id,
                planned_start: editingPhases[p.id]?.start
                    ? new Date(editingPhases[p.id].start).toISOString()
                    : undefined,
                planned_end: editingPhases[p.id]?.end
                    ? new Date(editingPhases[p.id].end).toISOString()
                    : undefined,
            })).filter(p => p.planned_start || p.planned_end);
            if (updates.length === 0) return;
            await updatePhases.mutateAsync({ engagementId: engId, phases: updates });
            toast.success('Phase dates updated');
            setEditingPhases({});
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to update phases'));
        }
    };

    // ── Reschedule (drag, keyboard, dialog) ────────────────────
    const reschedule = useRescheduleEngagement();
    // Saved range of an engagement (an open end stays open).
    const rangeOf = (e: Engagement): DateRange | null => (e.start_date ? { start: e.start_date, end: e.end_date } : null);

    const commitReschedule = async (eng: Engagement, next: DateRange) => {
        const from = rangeOf(eng);
        if (!from || sameRange(from, next)) { setDragPreview(null); return; }
        // The preview outline stays up while saving; the optimistic update
        // already draws the bar at the new dates.
        setDragPreview({ id: eng.id, range: next });
        const shiftDays = rangeShift(from, next);
        try {
            const saved = await reschedule.mutateAsync({
                id: eng.id, start_date: next.start, end_date: next.end, shiftDays, phasesBefore: eng.phases,
            });
            toast.success(`Rescheduled ${eng.name}`, {
                description: `${formatRange(from)} → ${formatRange(next)}`,
                duration: 10_000, // long enough to reach Undo
                action: {
                    label: 'Undo',
                    onClick: () => {
                        reschedule.mutate(
                            { id: eng.id, start_date: from.start, end_date: from.end,
                              shiftDays: shiftDays ? -shiftDays : null, phasesBefore: saved.phases },
                            {
                                onSuccess: () => toast.success(`Restored ${eng.name}'s dates`),
                                onError: err => toast.error(getErrorMessage(err, 'Failed to undo the reschedule')),
                            },
                        );
                    },
                },
            });
        } catch (err) {
            // useRescheduleEngagement rolled the bar back.
            toast.error(getErrorMessage(err, 'Failed to reschedule engagement'));
        } finally {
            setDragPreview(p => (p?.id === eng.id ? null : p));
        }
    };

    // The engagement as drawn: a previewed range moves the bar, and a move
    // (not a resize) carries the phases along.
    const displayed = (eng: Engagement): Engagement => {
        if (dragPreview?.id !== eng.id) return eng;
        const from = rangeOf(eng);
        const r = dragPreview.range;
        const shift = from ? rangeShift(from, r) : null;
        return {
            ...eng,
            start_date: r.start,
            end_date: r.end,
            phases: shift ? (eng.phases ?? []).map(p => ({
                ...p,
                planned_start: p.planned_start ? shiftIso(p.planned_start, shift) : null,
                planned_end: p.planned_end ? shiftIso(p.planned_end, shift) : null,
            })) : eng.phases,
        };
    };

    // Reschedule from the inspector: same gate as the bar.
    const canEditSelected = usePermission(selectedEngagement?.id, 'engagement_edit');
    const selectedLocked = selectedEngagement?.status === ENGAGEMENT_TERMINAL && !canOverrideWorkflow;

    // ── Gantt bar positioning ──────────────────────────────────
    const getPosition = (startDate: string | null, endDate: string | null) => {
        if (!startDate) return { left: 0, width: 0 };
        const eStart = parseISO(startDate);
        const eEnd = endDate ? parseISO(endDate) : eStart;
        const clampedStart = dateMax([eStart, viewStart]);
        const clampedEnd = dateMin([eEnd, viewEnd]);
        const leftDays = differenceInDays(clampedStart, viewStart);
        const widthDays = Math.max(differenceInDays(clampedEnd, clampedStart), 1);
        return {
            left: Math.max(0, Math.min((leftDays / totalDays) * 100, 100)),
            width: Math.max(0.5, Math.min((widthDays / totalDays) * 100, 100 - (leftDays / totalDays) * 100)),
        };
    };

    // "Today" marker position
    const todayPosition = useMemo(() => {
        const today = new Date();
        if (today < viewStart || today > viewEnd) return null;
        return (differenceInDays(today, viewStart) / totalDays) * 100;
    }, [viewStart, viewEnd, totalDays]);

    const nextMonth = () => setCurrentMonth(addMonths(currentMonth, 1));
    const prevMonth = () => setCurrentMonth(subMonths(currentMonth, 1));

    // Gantt header controls. The arrows step the default window a month, or
    // page a custom range by its own length; a month name or Today drops
    // any custom range and centers the 3-month window on that month.
    const hasCustomRange = !!(customRange?.start && customRange?.end);
    const shiftGantt = (dir: 1 | -1) => {
        if (hasCustomRange && customRange) {
            const s = parseISO(customRange.start), e = parseISO(customRange.end);
            const span = (Math.abs(differenceInDays(e, s)) + 1) * dir;
            setCustomRange({ start: format(addDays(s, span), 'yyyy-MM-dd'), end: format(addDays(e, span), 'yyyy-MM-dd') });
        } else {
            setCurrentMonth(m => addMonths(m, dir));
        }
    };
    const centerGanttOn = (month: Date) => {
        setCustomRange(null);
        setCurrentMonth(startOfMonth(month));
    };

    // Start editing phase dates (pre-populate with current values)
    const startEditPhases = (phases: EngagementPhase[]) => {
        const edits: Record<string, { start: string; end: string }> = {};
        for (const p of phases) {
            edits[p.id] = {
                start: p.planned_start ? format(parseISO(p.planned_start), 'yyyy-MM-dd') : '',
                end: p.planned_end ? format(parseISO(p.planned_end), 'yyyy-MM-dd') : '',
            };
        }
        setEditingPhases(edits);
    };

    // ── Calendar month-grid view ───────────────────────────────
    // One 7-column month grid per month in the current window (capped at 12),
    // with engagements rendered as chips on the days they span.
    const calendarMonths = useMemo(() => {
        const months: Date[] = [];
        let cursor = startOfMonth(viewStart);
        const last = startOfMonth(viewEnd);
        while (cursor <= last && months.length < 12) {
            months.push(cursor);
            cursor = addMonths(cursor, 1);
        }
        return months;
    }, [viewStart, viewEnd]);

    const engagementsOnDay = (day: Date) => {
        const d = +startOfDay(day);
        return filteredEngagements.filter(e => {
            if (!e.start_date) return false;
            const s = +startOfDay(parseISO(e.start_date));
            const en = +startOfDay(parseISO(e.end_date || e.start_date));
            return d >= s && d <= en;
        });
    };

    const renderCalendar = () => (
        <div className="space-y-6">
            {calendarMonths.map((month, mi) => {
                const gridStart = startOfWeek(startOfMonth(month), { weekStartsOn: 1 });
                const gridEnd = endOfWeek(endOfMonth(month), { weekStartsOn: 1 });
                const days = eachDayOfInterval({ start: gridStart, end: gridEnd });
                return (
                    <Card key={mi} className="border-slate-800 bg-slate-900/50 backdrop-blur-md overflow-hidden">
                        <CardContent className="p-0">
                            <div className="px-4 py-2 border-b border-slate-800 bg-slate-800/30 text-xs font-bold text-white/70 uppercase tracking-wider">
                                {format(month, 'MMMM yyyy')}
                            </div>
                            <div className="grid grid-cols-7 border-b border-slate-800/60">
                                {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => (
                                    <div key={d} className="px-2 py-1.5 text-[10px] font-semibold text-slate-500 uppercase text-center">{d}</div>
                                ))}
                            </div>
                            <div className="grid grid-cols-7">
                                {days.map((day, di) => {
                                    const inMonth = isSameMonth(day, month);
                                    const today = isToday(day);
                                    const dayEngs = engagementsOnDay(day);
                                    return (
                                        <div key={di} className={cn(
                                            'min-h-[96px] border-r border-b border-slate-800/40 p-1.5 space-y-1',
                                            !inMonth && 'bg-slate-950/40',
                                        )}>
                                            <div className={cn('text-[11px] font-medium mb-0.5',
                                                today ? 'text-primary font-bold' : inMonth ? 'text-slate-400' : 'text-slate-700')}>
                                                {today
                                                    ? <span className="inline-flex items-center justify-center h-5 w-5 rounded-full bg-primary/20 text-primary">{format(day, 'd')}</span>
                                                    : format(day, 'd')}
                                            </div>
                                            {dayEngs.slice(0, 3).map(eng => {
                                                const color = typeMap[eng.engagement_type]?.color || '#6366f1';
                                                const isStart = eng.start_date && isSameDay(parseISO(eng.start_date), day);
                                                return (
                                                    <button
                                                        key={eng.id}
                                                        onClick={() => setSelectedEngagement(eng)}
                                                        title={`${eng.name}${eng.client_name ? ' · ' + eng.client_name : ''}`}
                                                        className={cn(
                                                            'block w-full text-left truncate rounded px-1 py-0.5 text-[10px] font-medium transition-all hover:brightness-125',
                                                            selectedEngagement?.id === eng.id && 'ring-1 ring-primary',
                                                        )}
                                                        style={{ backgroundColor: color + '22', color }}
                                                    >
                                                        {isStart && '▸ '}{eng.name}
                                                    </button>
                                                );
                                            })}
                                            {dayEngs.length > 3 && (
                                                <Popover open={popoverDayKey === `${mi}-${di}`} onOpenChange={o => setPopoverDayKey(o ? `${mi}-${di}` : null)}>
                                                    <PopoverTrigger asChild>
                                                        <button className="w-full text-left text-[9px] font-medium text-slate-400 hover:text-white px-1 py-0.5 rounded hover:bg-slate-800/60 transition-colors">
                                                            +{dayEngs.length - 3} more
                                                        </button>
                                                    </PopoverTrigger>
                                                    <PopoverContent align="start" className="w-64 p-2 bg-slate-900 border-slate-800">
                                                        <div className="text-[11px] font-semibold text-slate-300 mb-1.5 px-1">{format(day, 'EEEE, MMM d')}</div>
                                                        <div className="space-y-1 max-h-64 overflow-y-auto">
                                                            {dayEngs.map(eng => {
                                                                const color = typeMap[eng.engagement_type]?.color || '#6366f1';
                                                                return (
                                                                    <button
                                                                        key={eng.id}
                                                                        onClick={() => { setSelectedEngagement(eng); setPopoverDayKey(null); }}
                                                                        className={cn('flex w-full items-center gap-2 rounded px-2 py-1.5 text-left transition-colors hover:bg-slate-800/60',
                                                                            selectedEngagement?.id === eng.id && 'bg-primary/10 ring-1 ring-primary/40')}
                                                                    >
                                                                        <span className="h-2 w-2 rounded-full shrink-0" style={{ backgroundColor: color }} />
                                                                        <span className="min-w-0">
                                                                            <span className="block text-xs font-medium text-white truncate">{eng.name}</span>
                                                                            {eng.client_name && <span className="block text-[10px] text-slate-500 truncate">{eng.client_name}</span>}
                                                                        </span>
                                                                    </button>
                                                                );
                                                            })}
                                                        </div>
                                                    </PopoverContent>
                                                </Popover>
                                            )}
                                        </div>
                                    );
                                })}
                            </div>
                        </CardContent>
                    </Card>
                );
            })}
            {calendarMonths.length === 0 && (
                <Card className="border-slate-800 bg-slate-900/50">
                    <CardContent className="py-16 text-center text-slate-500 text-sm">No engagements in this range.</CardContent>
                </Card>
            )}
        </div>
    );

    return (
        <DashboardLayout>
            <PageShell>
                {/* Header */}
                <PageHeader icon={GanttChart} title="Planning" actions={<>
                    <div className="flex items-center gap-3">
                        <div className="flex bg-slate-900 border border-slate-800 rounded-lg overflow-hidden">
                            <Button aria-label="Previous" variant="ghost" size="icon" onClick={prevMonth} disabled={timelineView === 'gantt' && !!(customRange?.start && customRange?.end)} className="text-slate-400 hover:text-white border-r border-slate-800 rounded-none h-9 w-9 disabled:opacity-30">
                                <ChevronLeft className="h-4 w-4" />
                            </Button>
                            <div className="px-4 flex items-center justify-center font-medium text-white min-w-[150px] text-sm">
                                {timelineView === 'gantt' && customRange?.start && customRange?.end
                                    ? `${format(parseISO(customRange.start), 'MMM d')} – ${format(parseISO(customRange.end), 'MMM d, yyyy')}`
                                    : format(currentMonth, 'MMMM yyyy')}
                            </div>
                            <Button aria-label="Next" variant="ghost" size="icon" onClick={nextMonth} disabled={timelineView === 'gantt' && !!(customRange?.start && customRange?.end)} className="text-slate-400 hover:text-white border-l border-slate-800 rounded-none h-9 w-9 disabled:opacity-30">
                                <ChevronRight className="h-4 w-4" />
                            </Button>
                        </div>
                        <Button onClick={() => setCreateDialogOpen(true)} className="bg-primary hover:bg-primary/90 text-white gap-2">
                            <Plus className="h-4 w-4" />
                            Propose Engagement
                        </Button>
                    </div>
                </>} />

                {/* Metrics */}
                <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
                    {[
                        { label: 'Proposed', value: metrics.proposed, sub: 'pending approval', icon: Sparkles, iconBg: 'bg-teal-500/10', iconColor: 'text-teal-400', clickable: false },
                        { label: 'Upcoming', value: metrics.upcoming, sub: 'being scoped', icon: CalendarDays, iconBg: 'bg-amber-500/10', iconColor: 'text-amber-400', clickable: false },
                        { label: 'Active', value: metrics.active, sub: 'planning to reporting', icon: Target, iconBg: 'bg-purple-500/10', iconColor: 'text-purple-400', clickable: false },
                        { label: 'Behind Schedule', value: metrics.late, sub: 'need attention', icon: AlertTriangle, iconBg: metrics.late > 0 ? 'bg-red-500/10' : 'bg-slate-800', iconColor: metrics.late > 0 ? 'text-red-400' : 'text-slate-500', clickable: false },
                        {
                            label: 'Growth Fit',
                            value: growthFitCount,
                            sub: isManageRole ? 'matches across team' : 'matches your focus',
                            icon: Target,
                            iconBg: growthFitCount > 0 ? 'bg-fuchsia-500/10' : 'bg-slate-800',
                            iconColor: growthFitCount > 0 ? 'text-fuchsia-400' : 'text-slate-500',
                            clickable: growthFitCount > 0,
                            active: growthFitOnly,
                        },
                    ].map(m => {
                        const Wrapper: React.ElementType = m.clickable ? 'button' : 'div';
                        return (
                            <Wrapper
                                key={m.label}
                                onClick={m.clickable ? () => setGrowthFitOnly(v => !v) : undefined}
                                className={cn(
                                    "relative overflow-hidden rounded-xl border bg-slate-900/60 backdrop-blur-md p-4 text-left transition-colors",
                                    m.clickable && "cursor-pointer hover:bg-slate-900/80",
                                    m.active ? "border-fuchsia-500/50 ring-1 ring-fuchsia-500/30" : "border-slate-800",
                                )}
                            >
                                <div className="flex items-center justify-between">
                                    <div>
                                        <p className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">{m.label}</p>
                                        <p className={cn("text-2xl font-black mt-1", m.label === 'Behind Schedule' && m.value > 0 ? 'text-red-400' : 'text-white')}>{m.value}</p>
                                        <p className="text-[10px] text-slate-600 mt-0.5">
                                            {m.active ? 'click to clear filter' : m.sub}
                                        </p>
                                    </div>
                                    <div className={cn("h-10 w-10 rounded-lg flex items-center justify-center", m.iconBg)}>
                                        <m.icon className={cn("h-5 w-5", m.iconColor)} />
                                    </div>
                                </div>
                            </Wrapper>
                        );
                    })}
                </div>

                {/* Tabs */}
                <Tabs value={activeTab} onValueChange={(v) => setActiveTab(v as TabType)}>
                    <SubTabsList>
                        <SubTabsTrigger value="timeline" icon={GanttChart} {...track('planning.view.switch')}>Timeline</SubTabsTrigger>
                        <SubTabsTrigger value="scheduling" icon={Users} {...track('planning.view.switch')}>Scheduling</SubTabsTrigger>
                    </SubTabsList>
                </Tabs>

                {/* ═══════ TIMELINE TAB ═══════ */}
                {activeTab === 'timeline' && (
                    <div className="grid lg:grid-cols-4 gap-6">
                        {/* View toggle + date-range picker */}
                        <div className="lg:col-span-4 flex flex-wrap items-center justify-between gap-3">
                            <div className="flex flex-wrap items-center gap-2">
                            <div className="flex items-center gap-1 bg-slate-900 border border-slate-800 rounded-lg p-1">
                                {([{ id: 'gantt' as const, label: 'Gantt', icon: GanttChart }, { id: 'calendar' as const, label: 'Calendar', icon: CalendarDays }]).map(v => (
                                    <button
                                        key={v.id}
                                        onClick={() => setTimelineView(v.id)}
                                        className={cn('flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition-colors',
                                            timelineView === v.id ? 'bg-primary/15 text-primary' : 'text-slate-400 hover:text-white hover:bg-slate-800/50')}
                                    >
                                        <v.icon className="h-3.5 w-3.5" />
                                        {v.label}
                                    </button>
                                ))}
                            </div>
                            <TooltipProvider delayDuration={200}>
                            <Tooltip>
                                <TooltipTrigger asChild>
                                    <button
                                        type="button"
                                        aria-pressed={conflictsOnly}
                                        onClick={() => setConflictsOnly(v => !v)}
                                        disabled={conflictedInView === 0 && !conflictsOnly}
                                        className={cn('flex items-center gap-1.5 px-3 py-1.5 rounded-lg border text-xs font-medium transition-colors disabled:opacity-50',
                                            conflictsOnly ? 'border-amber-500/50 bg-amber-500/10 text-amber-400'
                                                : conflictedInView > 0 ? 'border-slate-800 bg-slate-900 text-amber-400 hover:bg-slate-800/60'
                                                    : 'border-slate-800 bg-slate-900 text-slate-500')}
                                    >
                                        <UserX className="h-3.5 w-3.5" />
                                        {conflictedInView} {pluralize(conflictedInView, 'conflict')}
                                        {conflictsOnly && <span className="text-[10px] text-slate-400">· showing only these</span>}
                                    </button>
                                </TooltipTrigger>
                                <TooltipContent side="bottom" className="bg-popover border-border text-xs max-w-xs">
                                    Engagements in view with an assignee who is double-booked
                                    {canViewCalendar ? ' or out of office' : ''}. Click to show only those.
                                    {!canViewCalendar && <div className="mt-1 text-muted-foreground">Out-of-office checks need the calendar view permission.</div>}
                                </TooltipContent>
                            </Tooltip>
                            </TooltipProvider>
                            </div>
                            <div className="flex items-center gap-2">
                                <span className="text-xs text-slate-500">Custom range</span>
                                <Input
                                    type="date"
                                    aria-label="Range start"
                                    value={customRange?.start || ''}
                                    onChange={e => setCustomRange(r => ({ start: e.target.value, end: r?.end || e.target.value }))}
                                    className="h-8 w-[150px] bg-slate-900 border-slate-800 text-xs"
                                />
                                <span className="text-slate-600 text-xs">→</span>
                                <Input
                                    type="date"
                                    aria-label="Range end"
                                    value={customRange?.end || ''}
                                    onChange={e => setCustomRange(r => ({ start: r?.start || e.target.value, end: e.target.value }))}
                                    className="h-8 w-[150px] bg-slate-900 border-slate-800 text-xs"
                                />
                                {(customRange?.start || customRange?.end) && (
                                    <Button variant="ghost" size="sm" onClick={() => setCustomRange(null)} className="h-8 text-xs text-slate-400 hover:text-white">
                                        Clear
                                    </Button>
                                )}
                                {/* Snap-to-engagement picker */}
                                <Popover open={engPickerOpen} onOpenChange={setEngPickerOpen}>
                                    <PopoverTrigger asChild>
                                        <Button
                                            variant="outline"
                                            size="sm"
                                            role="combobox"
                                            className="h-8 w-[380px] justify-between gap-2 border-slate-800 bg-slate-900 text-[11px] text-slate-300 hover:bg-slate-800/60"
                                        >
                                            <span className="flex items-center gap-1.5 truncate">
                                                <Target className="h-3.5 w-3.5 text-slate-500 shrink-0" />
                                                <span className="truncate">{selectedEngagement ? selectedEngagement.name : 'Jump to engagement…'}</span>
                                            </span>
                                            <ChevronsUpDown className="h-3.5 w-3.5 text-slate-500 shrink-0" />
                                        </Button>
                                    </PopoverTrigger>
                                    <PopoverContent align="end" className="w-[480px] p-0 bg-slate-900 border-slate-800">
                                        <Command className="bg-slate-900">
                                            <CommandInput placeholder="Search engagements…" className="text-xs" />
                                            <CommandList>
                                                <CommandEmpty className="py-4 text-center text-xs text-slate-500">No engagements found.</CommandEmpty>
                                                <CommandGroup>
                                                    {allEngagements.filter(e => e.start_date).map(e => (
                                                        <CommandItem
                                                            key={e.id}
                                                            value={`${e.name} ${e.client_name || ''}`}
                                                            onSelect={() => snapToEngagement(e)}
                                                            className="gap-2 text-[11px]"
                                                        >
                                                            <span className="h-2 w-2 rounded-full shrink-0" style={{ backgroundColor: typeMap[e.engagement_type]?.color || '#6366f1' }} />
                                                            <span className="min-w-0 flex-1">
                                                                <span className="block truncate text-white">{e.name}</span>
                                                                {e.client_name && <span className="block truncate text-[10px] text-slate-500">{e.client_name}</span>}
                                                            </span>
                                                            {selectedEngagement?.id === e.id && <Check className="h-3.5 w-3.5 text-primary shrink-0" />}
                                                        </CommandItem>
                                                    ))}
                                                </CommandGroup>
                                            </CommandList>
                                        </Command>
                                    </PopoverContent>
                                </Popover>
                            </div>
                        </div>

                        {/* Timeline / Calendar */}
                        <div className="lg:col-span-3">
                            {timelineView === 'calendar' ? renderCalendar() : (<>
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-md overflow-hidden">
                                {isLoading && (
                                    <div className="absolute inset-0 bg-slate-950/20 backdrop-blur-xs z-10 flex items-center justify-center">
                                        <Spinner size="xl" className="text-primary" />
                                    </div>
                                )}
                                <CardContent className="p-0">
                                    {/* Month labels header. Laid out like a row (200px name column,
                                        then the track) so months and weeks sit over the bars below;
                                        the name column holds the window controls. */}
                                    <div className="flex items-stretch gap-3 px-3 border-l-2 border-l-transparent h-8 border-b border-slate-800 bg-slate-800/30">
                                        <div className="w-[200px] shrink-0 flex items-center gap-1">
                                            <Button aria-label={hasCustomRange ? 'Earlier range' : 'Previous month'} title={hasCustomRange ? 'Earlier range' : 'Previous month'}
                                                variant="ghost" size="icon" onClick={() => shiftGantt(-1)} className="h-6 w-6 text-slate-400 hover:text-white">
                                                <ChevronLeft className="h-4 w-4" />
                                            </Button>
                                            <Button variant="ghost" size="sm" onClick={() => centerGanttOn(new Date())}
                                                title="Center on this month" className="h-6 px-2 text-[11px] text-slate-400 hover:text-white">
                                                Today
                                            </Button>
                                            <Button aria-label={hasCustomRange ? 'Later range' : 'Next month'} title={hasCustomRange ? 'Later range' : 'Next month'}
                                                variant="ghost" size="icon" onClick={() => shiftGantt(1)} className="h-6 w-6 text-slate-400 hover:text-white">
                                                <ChevronRight className="h-4 w-4" />
                                            </Button>
                                        </div>
                                        <div className="relative flex-1">
                                            {monthLabels.map((m, i) => {
                                                const centered = !hasCustomRange && isSameMonth(m.month, currentMonth);
                                                return (
                                                    <button key={i} type="button" onClick={() => centerGanttOn(m.month)}
                                                        title={centered ? 'Centered' : `Center on ${m.label}`}
                                                        aria-current={centered ? 'date' : undefined}
                                                        className={cn(
                                                            'absolute top-0 h-full flex items-center px-3 text-xs font-bold uppercase tracking-wider border-r border-slate-700/30 truncate transition-colors',
                                                            centered ? 'text-white bg-primary/10' : 'text-white/60 hover:text-white hover:bg-slate-700/30',
                                                        )}
                                                        style={{ left: `${m.left}%`, width: `${m.width}%` }}
                                                    >{m.label}</button>
                                                );
                                            })}
                                        </div>
                                    </div>

                                    {/* Week tick marks */}
                                    <div className="flex items-stretch gap-3 px-3 border-l-2 border-l-transparent h-6 border-b border-slate-800/80 bg-slate-900/30">
                                        <div className="w-[200px] shrink-0" />
                                        <div className="relative flex-1">
                                            {weekMarkers.map((w, i) => {
                                                const pct = (differenceInDays(w, viewStart) / totalDays) * 100;
                                                if (pct < 0 || pct > 100) return null;
                                                return (
                                                    <div key={i} className="absolute top-0 h-full border-l border-slate-700/30 flex items-center pl-1.5"
                                                        style={{ left: `${pct}%` }}>
                                                        {/* No label in the last sliver: it would run past the edge. */}
                                                        {pct <= 96 && <span className="text-[9px] text-slate-600 font-medium whitespace-nowrap">{format(w, 'MMM d')}</span>}
                                                    </div>
                                                );
                                            })}
                                            {todayPosition !== null && (
                                                <div className="absolute top-0 h-full w-0.5 bg-red-500 z-10" style={{ left: `${todayPosition}%` }} />
                                            )}
                                        </div>
                                    </div>

                                    {/* Engagement type filter chips */}
                                    {visibleTypes.length > 0 && (
                                        <div className="flex items-center gap-2 px-3 py-2 border-b border-slate-800/50 bg-slate-800/10">
                                            <span className="text-[10px] text-slate-600 uppercase tracking-wider font-medium shrink-0">Type</span>
                                            <div className="flex items-center gap-1.5 flex-wrap">
                                                {visibleTypes.map(type => {
                                                    const isActive = filterTypes.includes(type);
                                                    const typeInfo = typeMap[type];
                                                    const color = typeInfo?.color || '#6366f1';
                                                    return (
                                                        <button
                                                            key={type}
                                                            onClick={() => toggleTypeFilter(type)}
                                                            className={cn(
                                                                'px-2.5 py-1 rounded-full text-[10px] font-medium transition-all border',
                                                                isActive
                                                                    ? 'border-transparent text-white shadow-sm'
                                                                    : 'border-slate-700 text-slate-400 hover:text-white hover:border-slate-500'
                                                            )}
                                                            style={isActive ? {
                                                                backgroundColor: color + '30',
                                                                color: color,
                                                                borderColor: color + '50',
                                                            } : {}}
                                                        >
                                                            <span
                                                                className="inline-block w-1.5 h-1.5 rounded-full mr-1.5"
                                                                style={{ backgroundColor: color }}
                                                            />
                                                            {type}
                                                        </button>
                                                    );
                                                })}
                                                {filterTypes.length > 0 && (
                                                    <button
                                                        onClick={() => setFilterTypes([])}
                                                        className="text-[10px] text-slate-500 hover:text-white px-1.5 py-1 transition-colors"
                                                    >
                                                        Clear
                                                    </button>
                                                )}
                                            </div>
                                        </div>
                                    )}

                                    {/* Engagement rows */}
                                    <TooltipProvider delayDuration={200}>
                                        <div className="divide-y divide-slate-800/50">
                                            {filteredEngagements.length === 0 && !isLoading ? (
                                                <div className="flex flex-col items-center justify-center py-16 text-center gap-3">
                                                    <GanttChart className="h-10 w-10 text-slate-700" />
                                                    <p className="text-sm text-slate-500">No engagements in this time range</p>
                                                    <Button variant="outline" size="sm" onClick={() => setCreateDialogOpen(true)}
                                                        className="border-primary/30 text-primary hover:bg-primary/10">
                                                        <Plus className="h-3.5 w-3.5 mr-1.5" /> Propose Engagement
                                                    </Button>
                                                </div>
                                            ) : (
                                                filteredEngagements.map(savedEng => {
                                                    const eng = displayed(savedEng);
                                                    const savedRange = rangeOf(savedEng);
                                                    const rowConflicts = conflicts.byEngagement.get(eng.id) ?? [];
                                                    const isProposed = eng.status === ENGAGEMENT_PIPELINE;
                                                    const isSelected = selectedEngagement?.id === eng.id;
                                                    const hasPhases = eng.phases && eng.phases.length > 0;
                                                    const health = hasPhases ? getOverallHealth(eng.phases, eng.status) : null;
                                                    const isLate = health && health.late > 0;
                                                    const matches = focusFitByEngagement.get(eng.id) ?? [];
                                                    const myMatch = matches.find(m => m.user_id === currentUser?.id);
                                                    const isGrowthFitForMe = !!myMatch;
                                                    const hasTeamFit = isManageRole && matches.length > 0;

                                                    return (
                                                        <div
                                                            key={eng.id}
                                                            className={cn(
                                                                'flex items-center gap-3 px-3 py-2.5 transition-colors cursor-pointer group',
                                                                isSelected ? 'bg-primary/5 border-l-2 border-l-primary'
                                                                    : isLate ? 'hover:bg-red-500/5 border-l-2 border-l-red-500/50'
                                                                    : 'hover:bg-slate-800/30 border-l-2 border-l-transparent'
                                                            )}
                                                            {...activate(() => setSelectedEngagement(savedEng))}
                                                        >
                                                            {/* Name column */}
                                                            <div className="w-[200px] shrink-0 min-w-0">
                                                                <div className="flex items-center gap-1.5">
                                                                    {isProposed && <Sparkles className="h-3 w-3 text-teal-400 shrink-0" />}
                                                                    {isLate && <AlertTriangle className="h-3 w-3 text-red-400 shrink-0" />}
                                                                    <StaffingConflictMarker conflicts={rowConflicts} />
                                                                    {(isGrowthFitForMe || hasTeamFit) && (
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
                                                                        style={{
                                                                            backgroundColor: (typeMap[eng.engagement_type]?.color || '#6366f1') + '20',
                                                                            color: typeMap[eng.engagement_type]?.color || '#6366f1',
                                                                        }}
                                                                    >
                                                                        <span
                                                                            className="w-1 h-1 rounded-full"
                                                                            style={{ backgroundColor: typeMap[eng.engagement_type]?.color || '#6366f1' }}
                                                                        />
                                                                        {eng.engagement_type}
                                                                    </span>
                                                                )}
                                                            </div>

                                                            {/* Timeline bar (drag to reschedule) */}
                                                            <GanttDragTrack
                                                                engagementId={savedEng.id}
                                                                engagementName={savedEng.name}
                                                                range={savedRange ?? { start: '', end: null }}
                                                                preview={dragPreview?.id === savedEng.id ? dragPreview.range : null}
                                                                editable={!!savedRange && (savedEng.status !== ENGAGEMENT_TERMINAL || canOverrideWorkflow)}
                                                                totalDays={totalDays}
                                                                getPosition={getPosition}
                                                                startVisible={!!savedEng.start_date && parseISO(savedEng.start_date) >= viewStart}
                                                                endVisible={parseISO(savedEng.end_date || savedEng.start_date!) <= viewEnd}
                                                                onPreview={r => setDragPreview(r ? { id: savedEng.id, range: r } : null)}
                                                                onCommit={r => commitReschedule(savedEng, r)}
                                                                className="flex-1 relative h-8 bg-slate-800/20 rounded overflow-hidden border border-slate-800/40"
                                                            >
                                                                {/* Conflicting days */}
                                                                {rowConflicts.map((c, ci) => {
                                                                    const cp = getPosition(`${c.start}T00:00:00`, c.end ? `${c.end}T00:00:00` : format(viewEnd, "yyyy-MM-dd'T'00:00:00"));
                                                                    return (
                                                                        <div key={ci} aria-hidden
                                                                            className="pointer-events-none absolute bottom-0 h-1 bg-amber-500/80 z-[6]"
                                                                            style={{ left: `${cp.left}%`, width: `${cp.width}%`, minWidth: '2px' }} />
                                                                    );
                                                                })}
                                                                {todayPosition !== null && (
                                                                    <div className="absolute top-0 h-full w-px bg-red-500/40 z-[5]"
                                                                        style={{ left: `${todayPosition}%` }} />
                                                                )}

                                                                {hasPhases ? (
                                                                    // Multi-segment phase bars
                                                                    eng.phases.map((phase: EngagementPhase) => {
                                                                        if (!phase.planned_start || !phase.planned_end) return null;
                                                                        const pos = getPosition(phase.planned_start, phase.planned_end);
                                                                        const phaseColor = ENGAGEMENT_PHASE[phase.phase_name];
                                                                        const phaseHealth = getPhaseHealth(phase, eng.status);
                                                                        if (!phaseColor) return null;

                                                                        return (
                                                                            <Tooltip key={phase.id}>
                                                                                <TooltipTrigger asChild>
                                                                                    <div
                                                                                        className={cn(
                                                                                            'absolute top-1 bottom-1 rounded-sm transition-opacity',
                                                                                            phaseColor.bg,
                                                                                            phaseHealth === 'late' ? 'opacity-90 ring-1 ring-red-500/60' :
                                                                                            phaseHealth === 'completed' ? 'opacity-30' :
                                                                                            phaseHealth === 'on-time' ? 'opacity-70' : 'opacity-40',
                                                                                            'hover:opacity-100'
                                                                                        )}
                                                                                        style={{ left: `${pos.left}%`, width: `${pos.width}%`, minWidth: '2px' }}
                                                                                    />
                                                                                </TooltipTrigger>
                                                                                <TooltipContent side="top" className="bg-slate-800 border-slate-700 text-xs">
                                                                                    <div className="flex items-center gap-1.5">
                                                                                        <div className={cn('w-2 h-2 rounded-full', phaseColor.bg)} />
                                                                                        <span className="font-semibold text-white">{phaseColor.label}</span>
                                                                                        {phaseHealth === 'late' && (
                                                                                            <Badge variant="outline" className="text-[8px] py-0 border-red-500/40 text-red-400 ml-1">LATE</Badge>
                                                                                        )}
                                                                                        {phaseHealth === 'completed' && (
                                                                                            <CheckCircle2 className="h-3 w-3 text-green-500 ml-1" />
                                                                                        )}
                                                                                    </div>
                                                                                    <div className="text-slate-500 mt-0.5">
                                                                                        {format(parseISO(phase.planned_start), 'MMM d')} – {format(parseISO(phase.planned_end), 'MMM d')}
                                                                                    </div>
                                                                                </TooltipContent>
                                                                            </Tooltip>
                                                                        );
                                                                    })
                                                                ) : (
                                                                    // Fallback: single bar for proposed (no phases yet)
                                                                    (() => {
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
                                                                    })()
                                                                )}
                                                            </GanttDragTrack>
                                                        </div>
                                                    );
                                                })
                                            )}
                                        </div>
                                    </TooltipProvider>
                                </CardContent>
                            </Card>

                            {/* Legend */}
                            <div className="flex items-center gap-5 mt-3 px-1">
                                {Object.entries(ENGAGEMENT_PHASE).map(([key, val]) => (
                                    <div key={key} className="flex items-center gap-1.5 text-[10px] text-slate-600">
                                        <div className={cn('w-3 h-2 rounded-sm', val.bg)} />
                                        <span>{val.label}</span>
                                    </div>
                                ))}
                                <div className="flex items-center gap-1.5 text-[10px] text-slate-600">
                                    <div className="w-3 h-2 rounded-sm bg-teal-500 opacity-50 border border-dashed border-teal-400/60" />
                                    <span>Proposed</span>
                                </div>
                                <div className="flex items-center gap-1.5 text-[10px] text-slate-600">
                                    <div className="w-3 h-0.5 bg-red-500 rounded" />
                                    <span>Today</span>
                                </div>
                                <div className="flex items-center gap-1.5 text-[10px] text-red-400">
                                    <AlertTriangle className="h-3 w-3" />
                                    <span>Late</span>
                                </div>
                                <div className="flex items-center gap-1.5 text-[10px] text-amber-400">
                                    <UserX className="h-3 w-3" />
                                    <span>Staffing conflict</span>
                                </div>
                                <span className="ml-auto text-[10px] text-slate-600">Drag a bar or its edges to reschedule</span>
                            </div>
                            </>)}
                        </div>

                        {/* Inspector Panel */}
                        <div className="lg:col-span-1">
                            <Card className="border-slate-800 bg-slate-900 border-l-4 border-l-primary sticky top-6">
                                <CardContent className="p-6">
                                    {!selectedEngagement ? (
                                        <div className="text-center py-10 space-y-3">
                                            <Target className="h-10 w-10 text-slate-700 mx-auto" />
                                            <p className="text-slate-500 text-sm italic">Select an engagement from the timeline</p>
                                        </div>
                                    ) : (
                                        <div className="space-y-5">
                                            <div>
                                                <Badge className={ENGAGEMENT_STATUS_BADGE[selectedEngagement.status] || ''}>
                                                    {ENGAGEMENT_STATUS_LABELS[selectedEngagement.status] ?? selectedEngagement.status}
                                                </Badge>
                                                <h3 className="text-lg font-bold text-white mt-2 leading-tight">{selectedEngagement.name}</h3>
                                                <p className="text-sm text-slate-400 mt-0.5">{selectedEngagement.client_name}</p>
                                            </div>

                                            <div className="space-y-2 text-sm">
                                                <div className="flex items-center gap-2 text-slate-400">
                                                    <Clock className="h-4 w-4 shrink-0" />
                                                    <span>
                                                        {selectedEngagement.start_date ? format(parseISO(selectedEngagement.start_date), 'MMM d, yyyy') : '?'}
                                                        {' – '}
                                                        {selectedEngagement.end_date ? format(parseISO(selectedEngagement.end_date), 'MMM d, yyyy') : 'Ongoing'}
                                                    </span>
                                                </div>
                                                {selectedEngagement.engagement_type && (
                                                    <div className="flex items-center gap-2 text-slate-400">
                                                        <Target className="h-4 w-4 shrink-0" />
                                                        <span>{selectedEngagement.engagement_type}</span>
                                                    </div>
                                                )}
                                                {selectedEngagement.assigned_users?.length > 0 && (
                                                    <div className="space-y-1.5">
                                                        <div className="flex items-center justify-between">
                                                            <div className="flex items-center gap-1.5 text-xs text-slate-500 font-medium uppercase tracking-wider">
                                                                <Users className="h-3 w-3" /> Team ({selectedEngagement.assigned_users.length})
                                                            </div>
                                                            <button
                                                                onClick={handleCopyInspectorEmails}
                                                                className="flex items-center gap-1 text-[10px] text-primary hover:text-primary/80 transition-colors"
                                                            >
                                                                {inspectorEmailsCopied
                                                                    ? <><Check className="h-3 w-3" />Copied!</>
                                                                    : <><Mail className="h-3 w-3" />Copy Emails</>}
                                                            </button>
                                                        </div>
                                                        <div className="space-y-2">
                                                            {teamByRole.map(({ role, members }) => (
                                                                <div key={role}>
                                                                    <div className="flex items-center gap-1.5 mb-1">
                                                                        <span className="text-[9px] font-semibold uppercase tracking-wider text-slate-500">{role}</span>
                                                                        <span className="text-[9px] text-slate-600">{members.length}</span>
                                                                        <div className="flex-1 h-px bg-slate-800/60" />
                                                                    </div>
                                                                    <div className="flex flex-wrap gap-1.5">
                                                                        {members.map((u) => (
                                                                            <div key={u.id} className="flex items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900/50 py-0.5 pl-0.5 pr-2">
                                                                                <UserAvatar user={u} className="h-5 w-5 ring-0 shadow-none" />
                                                                                <span className="text-[10px] text-slate-300">{u.full_name || u.username}</span>
                                                                            </div>
                                                                        ))}
                                                                    </div>
                                                                </div>
                                                            ))}
                                                        </div>
                                                    </div>
                                                )}
                                            </div>

                                            {/* Phase breakdown */}
                                            {selectedEngagement.phases?.length > 0 && (
                                                <div className="space-y-2">
                                                    <div className="flex items-center justify-between">
                                                        <p className="text-xs text-slate-500 font-medium uppercase tracking-wider">Phases</p>
                                                        {Object.keys(editingPhases).length === 0 ? (
                                                            <button
                                                                onClick={() => startEditPhases(selectedEngagement.phases)}
                                                                className="text-[10px] text-primary hover:text-primary/80"
                                                            >
                                                                Edit Dates
                                                            </button>
                                                        ) : (
                                                            <div className="flex gap-1.5">
                                                                <button
                                                                    onClick={() => setEditingPhases({})}
                                                                    className="text-[10px] text-slate-500 hover:text-slate-300"
                                                                >Cancel</button>
                                                                <button
                                                                    onClick={() => handleSavePhases(selectedEngagement.id, selectedEngagement.phases)}
                                                                    className="text-[10px] text-primary hover:text-primary/80 font-semibold"
                                                                >Save</button>
                                                            </div>
                                                        )}
                                                    </div>
                                                    <div className="space-y-1.5">
                                                        {selectedEngagement.phases.map((phase: EngagementPhase) => {
                                                            const phaseColor = ENGAGEMENT_PHASE[phase.phase_name];
                                                            const health = getPhaseHealth(phase, selectedEngagement.status);
                                                            const isEditing = !!editingPhases[phase.id];

                                                            return (
                                                                <div key={phase.id} className="rounded-lg border border-slate-800 bg-slate-950/50 p-2.5">
                                                                    <div className="flex items-center justify-between mb-1">
                                                                        <div className="flex items-center gap-1.5">
                                                                            <div className={cn('w-2 h-2 rounded-full', phaseColor?.bg || 'bg-slate-500')} />
                                                                            <span className="text-xs font-medium text-white">{phaseColor?.label || phase.phase_name}</span>
                                                                        </div>
                                                                        {health === 'late' && (
                                                                            <Badge variant="outline" className="text-[8px] py-0 border-red-500/40 text-red-400 gap-0.5">
                                                                                <AlertTriangle className="h-2.5 w-2.5" /> LATE
                                                                            </Badge>
                                                                        )}
                                                                        {health === 'on-time' && (
                                                                            <Badge variant="outline" className="text-[8px] py-0 border-green-500/40 text-green-400">
                                                                                ON TIME
                                                                            </Badge>
                                                                        )}
                                                                        {health === 'completed' && (
                                                                            <CheckCircle2 className="h-3 w-3 text-green-500" />
                                                                        )}
                                                                    </div>
                                                                    {isEditing ? (
                                                                        <div className="grid grid-cols-2 gap-1.5 mt-1">
                                                                            <Input
                                                                                type="date"
                                                                                value={editingPhases[phase.id]?.start || ''}
                                                                                onChange={e => setEditingPhases({
                                                                                    ...editingPhases,
                                                                                    [phase.id]: { ...editingPhases[phase.id], start: e.target.value },
                                                                                })}
                                                                                className="bg-slate-800 border-slate-700 text-[10px] h-7 px-1.5"
                                                                            />
                                                                            <Input
                                                                                type="date"
                                                                                value={editingPhases[phase.id]?.end || ''}
                                                                                onChange={e => setEditingPhases({
                                                                                    ...editingPhases,
                                                                                    [phase.id]: { ...editingPhases[phase.id], end: e.target.value },
                                                                                })}
                                                                                className="bg-slate-800 border-slate-700 text-[10px] h-7 px-1.5"
                                                                            />
                                                                        </div>
                                                                    ) : (
                                                                        <p className="text-[10px] text-slate-500">
                                                                            {phase.planned_start ? format(parseISO(phase.planned_start), 'MMM d') : '?'}
                                                                            {' – '}
                                                                            {phase.planned_end ? format(parseISO(phase.planned_end), 'MMM d, yyyy') : '?'}
                                                                        </p>
                                                                    )}
                                                                </div>
                                                            );
                                                        })}
                                                    </div>
                                                </div>
                                            )}

                                            {/* Actions */}
                                            <div className="pt-3 space-y-2">
                                                {canEditSelected && !selectedLocked && selectedEngagement.start_date && (
                                                    <Button variant="outline" onClick={() => setRescheduleOpen(true)}
                                                        className="w-full border-slate-700 text-slate-300 hover:text-white gap-2">
                                                        <CalendarClock className="h-4 w-4" /> Reschedule…
                                                    </Button>
                                                )}
                                                {selectedEngagement.status === ENGAGEMENT_PIPELINE && (
                                                    <Button
                                                        onClick={() => handlePromote(selectedEngagement.id)}
                                                        className="w-full bg-amber-600 hover:bg-amber-700 text-white gap-2"
                                                        disabled={updateEngagement.isPending}
                                                    >
                                                        {updateEngagement.isPending ? (
                                                            <Spinner />
                                                        ) : (
                                                            <Play className="h-4 w-4" />
                                                        )}
                                                        Promote to Planning
                                                    </Button>
                                                )}
                                                <div className="flex gap-2">
                                                    <Button variant="outline"
                                                        onClick={() => router.push(`/engagements/${selectedEngagement.id}`)}
                                                        className="flex-1 border-slate-700 text-slate-300 hover:text-white">
                                                        View Details
                                                    </Button>
                                                    {selectedEngagement.status !== ENGAGEMENT_PIPELINE && (
                                                        <Button variant="outline"
                                                            onClick={() => router.push(`/engagements/${selectedEngagement.id}/edit?from=planning`)}
                                                            className="flex-1 border-primary/30 text-primary hover:bg-primary/10 gap-1.5">
                                                            <Pencil className="h-3.5 w-3.5" /> Edit
                                                        </Button>
                                                    )}
                                                    {selectedEngagement.status === ENGAGEMENT_PIPELINE && (
                                                        <DropdownMenu>
                                                            <DropdownMenuTrigger asChild>
                                                                <Button aria-label="More actions" variant="outline" size="icon" className="border-slate-700 text-slate-400 hover:text-white">
                                                                    <MoreVertical className="h-4 w-4" />
                                                                </Button>
                                                            </DropdownMenuTrigger>
                                                            <DropdownMenuContent align="end" className="w-40">
                                                                <DropdownMenuItem onClick={() => router.push(`/engagements/${selectedEngagement.id}`)}>
                                                                    <Pencil className="h-4 w-4 mr-2" /> Edit
                                                                </DropdownMenuItem>
                                                                <DropdownMenuSeparator />
                                                                <DropdownMenuItem onClick={() => handleDelete(selectedEngagement.id)} className="text-red-400 focus:text-red-400">
                                                                    <Trash2 className="h-4 w-4 mr-2" /> Delete
                                                                </DropdownMenuItem>
                                                            </DropdownMenuContent>
                                                        </DropdownMenu>
                                                    )}
                                                </div>
                                            </div>
                                        </div>
                                    )}
                                </CardContent>
                            </Card>
                        </div>
                    </div>
                )}

                {/* ═══════ SCHEDULING TAB ═══════ */}
                {activeTab === 'scheduling' && (
                    <Card className="border-slate-800 bg-slate-900/50 border-t-4 border-t-indigo-500">
                        <CardContent className="p-5">
                            <SchedulingAssistant
                                defaultStart={startOfMonth(currentMonth)}
                                defaultEnd={endOfMonth(currentMonth)}
                                onSelectUsers={setFilterUserIds}
                                selectedUserIds={filterUserIds}
                            />
                        </CardContent>
                    </Card>
                )}

                <ConfirmDialog />

                {selectedEngagement?.start_date && (
                    <RescheduleDialog
                        open={rescheduleOpen}
                        onOpenChange={setRescheduleOpen}
                        engagementName={selectedEngagement.name}
                        range={{ start: selectedEngagement.start_date, end: selectedEngagement.end_date }}
                        onSave={r => { setRescheduleOpen(false); commitReschedule(selectedEngagement, r); }}
                    />
                )}

                {/* ═══════ CREATE DIALOG ═══════ */}
                <Dialog open={createDialogOpen} onOpenChange={setCreateDialogOpen}>
                    <DialogContent className="bg-slate-900 border-slate-800 text-white sm:max-w-[500px]">
                        <form onSubmit={handleCreate}>
                            <DialogHeader>
                                <DialogTitle className="flex items-center gap-2">
                                    <Sparkles className="h-5 w-5 text-teal-400" />
                                    Propose Engagement
                                </DialogTitle>
                            </DialogHeader>
                            <div className="grid gap-4 py-4">
                                <div className="space-y-2">
                                    <Label>Engagement Name *</Label>
                                    <Input
                                        value={newEngagement.name}
                                        onChange={e => setNewEngagement({ ...newEngagement, name: e.target.value })}
                                        placeholder="e.g., Annual Pentest — Acme Corp"
                                        className="bg-slate-800 border-slate-700" required
                                    />
                                </div>
                                <div className="grid grid-cols-2 gap-4">
                                    <div className="space-y-2">
                                        <Label>Client *</Label>
                                        <Select value={newEngagement.client_id}
                                            onValueChange={(val) => {
                                                const c = clients.find((c) => c.id === val);
                                                setNewEngagement({ ...newEngagement, client_id: val, client_name: c?.name || '' });
                                            }}>
                                            <SelectTrigger className="bg-slate-800 border-slate-700"><SelectValue placeholder="Select client..." /></SelectTrigger>
                                            <SelectContent className="bg-slate-800 border-slate-700">
                                                {clients.map((c) => (
                                                    <SelectItem key={c.id} value={c.id} className="text-white">{c.name}</SelectItem>
                                                ))}
                                            </SelectContent>
                                        </Select>
                                    </div>
                                    <div className="space-y-2">
                                        <Label>Type</Label>
                                        <Select value={newEngagement.engagement_type}
                                            onValueChange={(val) => setNewEngagement({ ...newEngagement, engagement_type: val })}>
                                            <SelectTrigger className="bg-slate-800 border-slate-700"><SelectValue placeholder="Select type..." /></SelectTrigger>
                                            <SelectContent className="bg-slate-800 border-slate-700">
                                                {engagementTypes.map((t) => (
                                                    <SelectItem key={t.name} value={t.name} className="text-white">{t.description || t.name}</SelectItem>
                                                ))}
                                            </SelectContent>
                                        </Select>
                                    </div>
                                </div>
                                <div className="grid grid-cols-2 gap-4">
                                    <div className="space-y-2">
                                        <Label>Proposed Start *</Label>
                                        <Input type="date" value={newEngagement.start_date}
                                            onChange={e => setNewEngagement({ ...newEngagement, start_date: e.target.value })}
                                            className="bg-slate-800 border-slate-700 text-sm" required />
                                    </div>
                                    <div className="space-y-2">
                                        <Label>Proposed End *</Label>
                                        <Input type="date" value={newEngagement.end_date}
                                            onChange={e => setNewEngagement({ ...newEngagement, end_date: e.target.value })}
                                            className="bg-slate-800 border-slate-700 text-sm" required />
                                    </div>
                                </div>
                                <div className="space-y-2">
                                    <Label>Description</Label>
                                    <Input value={newEngagement.description}
                                        onChange={e => setNewEngagement({ ...newEngagement, description: e.target.value })}
                                        placeholder="Brief scope or notes..." className="bg-slate-800 border-slate-700" />
                                </div>
                            </div>
                            <DialogFooter>
                                <Button type="button" variant="outline" onClick={() => setCreateDialogOpen(false)} className="border-slate-700">Cancel</Button>
                                <Button type="submit" className="bg-primary hover:bg-primary/90" disabled={createEngagement.isPending}>
                                    {createEngagement.isPending
                                        ? <><Spinner className="mr-2" /> Creating...</>
                                        : <><Sparkles className="h-4 w-4 mr-2" /> Create Proposal</>}
                                </Button>
                            </DialogFooter>
                        </form>
                    </DialogContent>
                </Dialog>
            </PageShell>
        </DashboardLayout>
    );
}
