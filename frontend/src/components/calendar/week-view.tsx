'use client';

/**
 * week-view.tsx — Work Week (Mon-Fri) grid for /calendar
 *
 * Same event-tile look as the Month grid but with 5 taller columns so
 * more events fit before we hit the "+N more" affordance. Density cap is
 * higher than Month (8 vs 3) because each column has ~3x the height.
 *
 * Weekend (Sat/Sun) is intentionally skipped — this is a RedWire ops
 * planner and weekend engagement work is rare enough that hiding those
 * columns is worth the horizontal room.
 *
 * All-day events sit in a band row under the day headers, one bar across
 * the days each covers (lib/calendar-bands). Timed events show their start
 * time. Clicking empty space in a column opens the create dialog for that
 * day (`onCreateAt`).
 */

import { useMemo, useState } from 'react';
import { Card, CardContent } from '@/components/ui/card';
import {
    format, parseISO, startOfWeek, addDays,
    isSameDay, isWithinInterval,
} from 'date-fns';
import { cn } from '@/lib/utils';
import { ENGAGEMENT_PHASE, ENGAGEMENT_DEFAULT_TILE } from '@/lib/engagement-phase';
import { Target, Clock, TreePalm } from 'lucide-react';
import type { FeedItem } from '@/lib/hooks/use-calendar';
import { formatTime } from '@/lib/dates';
import { isAllDayItem, layoutBands } from '@/lib/calendar-bands';
import { DayEventsPopover } from './day-events-popover';
import { BandRow } from './band-row';


const WEEK_CAP = 8;

interface WeekViewProps {
    currentDate: Date;
    feed: FeedItem[];
    onSelect: (event: FeedItem) => void;
    onJumpToDay?: (day: Date) => void;
    /** Click on a column's empty space: create an event that day. */
    onCreateAt?: (day: Date) => void;
}

export function WeekView({ currentDate, feed, onSelect, onJumpToDay, onCreateAt }: WeekViewProps) {
    // Monday of the visible week (weekStartsOn: 1). Work Week = Mon-Fri only.
    const weekStart = startOfWeek(currentDate, { weekStartsOn: 1 });
    const days = useMemo(
        () => Array.from({ length: 5 }, (_, i) => addDays(weekStart, i)),
        [weekStart],
    );
    const [popoverDay, setPopoverDay] = useState<Date | null>(null);
    const lanes = useMemo(() => layoutBands(days, feed), [days, feed]);

    return (
        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-md overflow-hidden">
            <CardContent className="p-0">
                {/* Day headers */}
                <div className="grid grid-cols-5 border-b border-slate-800 bg-slate-800/30">
                    {days.map(day => {
                        const isToday = isSameDay(day, new Date());
                        return (
                            <button
                                key={day.toString()}
                                onClick={() => onJumpToDay?.(day)}
                                className={cn(
                                    'py-3 px-2 text-center border-r border-slate-800 last:border-r-0 transition-colors',
                                    isToday ? 'bg-primary/5' : 'hover:bg-slate-800/40',
                                )}
                            >
                                <div className="text-[10px] font-bold text-slate-500 uppercase tracking-widest">
                                    {format(day, 'EEE')}
                                </div>
                                <div className={cn(
                                    'text-lg font-bold mt-0.5',
                                    isToday ? 'text-primary' : 'text-white',
                                )}>
                                    {format(day, 'd')}
                                </div>
                            </button>
                        );
                    })}
                </div>

                {/* All-day bands */}
                {lanes.length > 0 && (
                    <div className="border-b border-slate-800 py-1 space-y-1">
                        {lanes.map((lane, i) => (
                            <BandRow key={i} lane={lane} columns={5} onSelect={onSelect} />
                        ))}
                    </div>
                )}

                {/* Day columns */}
                <div className="grid grid-cols-5 min-h-[500px]">
                    {days.map(day => {
                        const dayEvents = feed.filter(e => {
                            if (!e.start || !e.end || isAllDayItem(e)) return false;
                            const start = parseISO(e.start);
                            const end = parseISO(e.end);
                            return isSameDay(start, day) || isWithinInterval(day, { start, end });
                        });
                        const shown = dayEvents.slice(0, WEEK_CAP);
                        const hidden = dayEvents.length - shown.length;
                        const isToday = isSameDay(day, new Date());

                        return (
                            <div
                                key={day.toString()}
                                onClick={e => { if (e.target === e.currentTarget) onCreateAt?.(day); }}
                                title={onCreateAt ? 'Click empty space to add an event' : undefined}
                                className={cn(
                                    'p-2 border-r border-slate-800 last:border-r-0 space-y-1.5',
                                    onCreateAt && 'cursor-pointer hover:bg-slate-800/10',
                                    isToday && 'bg-primary/[0.03]',
                                )}
                            >
                                {dayEvents.length === 0 ? (
                                    <div className="text-[10px] text-slate-700 italic pt-2 pointer-events-none">Empty</div>
                                ) : (
                                    <>
                                        {shown.map(event => {
                                            const phaseStyle = event.type === 'engagement' && event.phase
                                                ? ENGAGEMENT_PHASE[event.phase] : null;
                                            const tile = event.type === 'engagement'
                                                ? (phaseStyle?.tile ?? ENGAGEMENT_DEFAULT_TILE)
                                                : event.type === 'ooo'
                                                    ? 'bg-red-500/10 border-red-500/20 text-red-400 border-l-red-500'
                                                    : 'bg-blue-500/10 border-blue-500/20 text-blue-400 border-l-blue-500';
                                            const Icon = event.type === 'engagement' ? Target
                                                : event.type === 'ooo' ? TreePalm : Clock;
                                            return (
                                                <button
                                                    key={event.id}
                                                    onClick={() => onSelect(event)}
                                                    title={event.title}
                                                    className={cn(
                                                        'w-full text-left text-[10px] p-1.5 rounded-md border cursor-pointer hover:brightness-125 transition-all border-l-[3px] shadow-sm font-bold flex items-center gap-1.5',
                                                        tile,
                                                    )}
                                                >
                                                    <Icon className="h-2.5 w-2.5 shrink-0" />
                                                    {event.type !== 'engagement' && isSameDay(parseISO(event.start), day) && (
                                                        <span className="shrink-0 font-medium opacity-70">{formatTime(parseISO(event.start))}</span>
                                                    )}
                                                    <span className="truncate">{event.title}</span>
                                                </button>
                                            );
                                        })}
                                        {hidden > 0 && (
                                            <DayEventsPopover
                                                open={popoverDay?.getTime() === day.getTime()}
                                                onOpenChange={o => setPopoverDay(o ? day : null)}
                                                day={day}
                                                events={dayEvents}
                                                onSelect={event => {
                                                    onSelect(event);
                                                    setPopoverDay(null);
                                                }}
                                            >
                                                <button className="w-full text-[10px] text-slate-400 hover:text-white bg-slate-800/40 hover:bg-slate-800 rounded-md py-1 transition-colors">
                                                    +{hidden} more…
                                                </button>
                                            </DayEventsPopover>
                                        )}
                                    </>
                                )}
                            </div>
                        );
                    })}
                </div>
            </CardContent>
        </Card>
    );
}
