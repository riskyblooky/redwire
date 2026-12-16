'use client';

/**
 * personal-gantt.tsx — Personal Gantt timeline view for /calendar
 *
 * A 3-month sliding Gantt chart driven by the same feed that powers the
 * month grid on /calendar. Rows are grouped:
 *
 *   Engagements → one row per unique `engagement_id`, with phase-colored
 *                 segments per feed item (SCOPING / PLANNING / IN_PROGRESS /
 *                 REPORTING). Feed items without a phase collapse into a
 *                 single purple bar spanning the engagement window.
 *   Events      → one row per ops event (blue)
 *   Out of Office → one row per OOO block (red)
 *
 * The header rows (month labels, week ticks, today line, and the
 * previous / Today / next + click-a-month controls) are the shared
 * GanttHeader also used by /planning; the window here is always the 3
 * months around `currentMonth`, so every control just moves that month
 * via onNavigate. Bar positioning stays local (its rows differ from
 * /planning's draggable ones).
 *
 * Clicking a bar surfaces the same inspector event shape as the month
 * grid so the parent's inspector sidebar keeps working unchanged.
 */

import { useMemo } from 'react';
import { Card, CardContent } from '@/components/ui/card';
import {
    Tooltip,
    TooltipContent,
    TooltipProvider,
    TooltipTrigger,
} from '@/components/ui/tooltip';
import {
    format, startOfMonth, endOfMonth, addMonths, subMonths,
    parseISO, differenceInDays,
    max as dateMax, min as dateMin,
} from 'date-fns';
import { cn } from '@/lib/utils';
import { Target, Clock, TreePalm, CalendarDays } from 'lucide-react';
import type { FeedItem } from '@/lib/hooks/use-calendar';
import { activate } from '@/lib/a11y';
import { ENGAGEMENT_PHASE } from '@/lib/engagement-phase';
import { GanttHeader } from '@/components/planning/gantt-header';
import { ganttTodayPct, ganttTotalDays } from '@/lib/gantt-header';


interface PersonalGanttViewProps {
    currentMonth: Date;
    /** Move the window: the 3 months shown are centered on this date's month. */
    onNavigate: (month: Date) => void;
    feed: FeedItem[];
    onSelect: (event: FeedItem) => void;
    selectedId?: string | null;
}

interface GanttRow {
    key: string;
    label: string;
    sublabel?: string;
    icon: 'engagement' | 'event' | 'ooo';
    items: FeedItem[];
}

export function PersonalGanttView({
    currentMonth,
    onNavigate,
    feed,
    onSelect,
    selectedId,
}: PersonalGanttViewProps) {
    // 3-month sliding window centered on the currently-visible month
    const { viewStart, viewEnd } = useMemo(() => ({
        viewStart: startOfMonth(subMonths(currentMonth, 1)),
        viewEnd: endOfMonth(addMonths(currentMonth, 1)),
    }), [currentMonth]);
    const totalDays = ganttTotalDays(viewStart, viewEnd);
    const todayPosition = useMemo(() => ganttTodayPct(viewStart, viewEnd), [viewStart, viewEnd]);

    // Position a single feed item's bar within the viewport
    const getPosition = (start: string, end: string) => {
        const s = parseISO(start);
        const e = parseISO(end);
        const clampedStart = dateMax([s, viewStart]);
        const clampedEnd = dateMin([e, viewEnd]);
        const leftDays = differenceInDays(clampedStart, viewStart);
        const widthDays = Math.max(differenceInDays(clampedEnd, clampedStart), 1);
        return {
            left: Math.max(0, Math.min((leftDays / totalDays) * 100, 100)),
            width: Math.max(0.5, Math.min((widthDays / totalDays) * 100, 100 - (leftDays / totalDays) * 100)),
        };
    };

    // Group feed items into rows.
    //   - Engagements group by engagement_id (their phase items live together)
    //   - Events and OOO each get one row per item
    // Only feed items that overlap the viewport survive.
    const rows: GanttRow[] = useMemo(() => {
        const inWindow = feed.filter(item => {
            if (!item.start || !item.end) return false;
            const s = parseISO(item.start);
            const e = parseISO(item.end);
            return s <= viewEnd && e >= viewStart;
        });

        const engagementBuckets = new Map<string, FeedItem[]>();
        const events: FeedItem[] = [];
        const ooos: FeedItem[] = [];

        for (const item of inWindow) {
            if (item.type === 'engagement') {
                const key = item.engagement_id || item.id;
                const existing = engagementBuckets.get(key) || [];
                existing.push(item);
                engagementBuckets.set(key, existing);
            } else if (item.type === 'ooo') {
                ooos.push(item);
            } else {
                events.push(item);
            }
        }

        const engagementRows: GanttRow[] = Array.from(engagementBuckets.entries())
            .map(([key, items]): GanttRow => {
                // Sort phase items chronologically so tooltips read left-to-right
                items.sort((a, b) => parseISO(a.start).getTime() - parseISO(b.start).getTime());
                // The first item's title has shape "<engagement name> (<client>)" —
                // use it as the row label so we don't need a second lookup.
                const first = items[0];
                return {
                    key: `eng-${key}`,
                    label: first.title,
                    sublabel: undefined,
                    icon: 'engagement',
                    items,
                };
            })
            // Sort rows by earliest bar start so the timeline reads top-to-bottom
            .sort((a, b) => {
                const aStart = Math.min(...a.items.map(i => parseISO(i.start).getTime()));
                const bStart = Math.min(...b.items.map(i => parseISO(i.start).getTime()));
                return aStart - bStart;
            });

        const eventRows: GanttRow[] = events
            .sort((a, b) => parseISO(a.start).getTime() - parseISO(b.start).getTime())
            .map(e => ({
                key: `ev-${e.id}`,
                label: e.title,
                icon: 'event',
                items: [e],
            }));

        const oooRows: GanttRow[] = ooos
            .sort((a, b) => parseISO(a.start).getTime() - parseISO(b.start).getTime())
            .map(o => ({
                key: `ooo-${o.id}`,
                label: o.title,
                icon: 'ooo',
                items: [o],
            }));

        return [...engagementRows, ...eventRows, ...oooRows];
    }, [feed, viewStart, viewEnd]);

    return (
        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-md overflow-hidden">
            <CardContent className="p-0">
                <GanttHeader
                    viewStart={viewStart}
                    viewEnd={viewEnd}
                    centeredMonth={currentMonth}
                    onShift={dir => onNavigate(addMonths(currentMonth, dir))}
                    onCenter={onNavigate}
                    rowClassName="border-l-2 border-l-transparent"
                    gutterClassName="px-2 border-r border-slate-800"
                />

                {/* Rows */}
                <TooltipProvider delayDuration={200}>
                    {rows.length === 0 ? (
                        <div className="flex flex-col items-center justify-center py-16 text-center gap-3">
                            <CalendarDays className="h-10 w-10 text-slate-700" />
                            <p className="text-sm text-slate-500">Nothing scheduled in this window</p>
                            <p className="text-xs text-slate-600">
                                Try widening the range or turning off filters
                            </p>
                        </div>
                    ) : (
                        <div className="divide-y divide-slate-800/50">
                            {rows.map(row => {
                                const isSelected = row.items.some(i => i.id === selectedId);
                                return (
                                    <div
                                        key={row.key}
                                        className={cn(
                                            'flex items-center transition-colors border-l-2',
                                            isSelected
                                                ? 'bg-primary/5 border-l-primary'
                                                : 'hover:bg-slate-800/30 border-l-transparent',
                                        )}
                                    >
                                        {/* Name column */}
                                        <div className="w-[200px] shrink-0 min-w-0 px-3 py-2.5 border-r border-slate-800/50">
                                            <div className="flex items-center gap-1.5 min-w-0">
                                                {row.icon === 'engagement' && (
                                                    <Target className="h-3 w-3 text-purple-400 shrink-0" />
                                                )}
                                                {row.icon === 'event' && (
                                                    <Clock className="h-3 w-3 text-blue-400 shrink-0" />
                                                )}
                                                {row.icon === 'ooo' && (
                                                    <TreePalm className="h-3 w-3 text-red-400 shrink-0" />
                                                )}
                                                <span className="text-xs font-medium text-white truncate">
                                                    {row.label}
                                                </span>
                                            </div>
                                            {row.sublabel && (
                                                <span className="text-[10px] text-slate-600 truncate block ml-4.5">
                                                    {row.sublabel}
                                                </span>
                                            )}
                                        </div>

                                        {/* Timeline lane */}
                                        <div className="flex-1 relative h-10 bg-slate-800/20 border-y border-slate-800/40">
                                            {todayPosition !== null && (
                                                <div
                                                    className="absolute top-0 h-full w-px bg-red-500/40 z-[5]"
                                                    style={{ left: `${todayPosition}%` }}
                                                />
                                            )}
                                            {row.items.map(item => {
                                                const pos = getPosition(item.start, item.end);
                                                let barClass = '';
                                                let tooltipLabel = item.title;

                                                if (item.type === 'engagement') {
                                                    const phaseColor = item.phase
                                                        ? ENGAGEMENT_PHASE[item.phase]
                                                        : null;
                                                    barClass = phaseColor?.bg || 'bg-purple-500';
                                                    tooltipLabel = phaseColor
                                                        ? `${phaseColor.label} — ${format(parseISO(item.start), 'MMM d')} → ${format(parseISO(item.end), 'MMM d')}`
                                                        : item.title;
                                                } else if (item.type === 'ooo') {
                                                    barClass = 'bg-red-500';
                                                } else {
                                                    barClass = 'bg-blue-500';
                                                }

                                                return (
                                                    <Tooltip key={item.id}>
                                                        <TooltipTrigger asChild>
                                                            <div
                                                                {...activate(() => onSelect(item))}
                                                                aria-label={tooltipLabel}
                                                                className={cn(
                                                                    'absolute top-1.5 bottom-1.5 rounded-sm cursor-pointer transition-opacity hover:opacity-100',
                                                                    barClass,
                                                                    selectedId === item.id ? 'opacity-100 ring-1 ring-white/50' : 'opacity-70',
                                                                )}
                                                                style={{
                                                                    left: `${pos.left}%`,
                                                                    width: `${pos.width}%`,
                                                                    minWidth: '3px',
                                                                }}
                                                            />
                                                        </TooltipTrigger>
                                                        <TooltipContent
                                                            side="top"
                                                            className="bg-slate-800 border-slate-700 text-xs"
                                                        >
                                                            <p className="font-semibold text-white">{tooltipLabel}</p>
                                                            <p className="text-slate-500 mt-0.5">
                                                                {format(parseISO(item.start), 'MMM d, yyyy')}
                                                                {' — '}
                                                                {format(parseISO(item.end), 'MMM d, yyyy')}
                                                            </p>
                                                        </TooltipContent>
                                                    </Tooltip>
                                                );
                                            })}
                                        </div>
                                    </div>
                                );
                            })}
                        </div>
                    )}
                </TooltipProvider>
            </CardContent>
        </Card>
    );
}
