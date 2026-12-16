'use client';

/**
 * The two header rows of a Gantt (month labels, week ticks + today line),
 * shared by /planning and /calendar. Laid out like the chart's rows: a
 * 200px gutter, then the track. The gutter holds the window controls
 * (previous / Today / next); each month name is a button that centers the
 * window on that month, with the centered one highlighted.
 *
 * The page owns the window model: it passes the window edges and handles
 * onShift / onCenter. Row and gutter classes come from the page so the
 * header lines up with its own rows.
 */
import { useMemo } from 'react';
import { format, isSameMonth } from 'date-fns';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { ganttMonthLabels, ganttTodayPct, ganttWeekTicks } from '@/lib/gantt-header';

export interface GanttHeaderProps {
    viewStart: Date;
    viewEnd: Date;
    /** The month the window is centered on (highlighted); null when none is (e.g. a custom range). */
    centeredMonth: Date | null;
    /** Step the window back (-1) or forward (1). */
    onShift: (dir: 1 | -1) => void;
    /** Center the window on a month (also used by Today). */
    onCenter: (month: Date) => void;
    /** What the arrows step by, for their labels. */
    shiftUnit?: 'month' | 'range';
    /** Classes for both rows (padding / gap / left border) to match the chart rows. */
    rowClassName?: string;
    /** Classes for the 200px gutter of both rows. */
    gutterClassName?: string;
}

export function GanttHeader({
    viewStart, viewEnd, centeredMonth, onShift, onCenter,
    shiftUnit = 'month', rowClassName, gutterClassName,
}: GanttHeaderProps) {
    const monthLabels = useMemo(() => ganttMonthLabels(viewStart, viewEnd), [viewStart, viewEnd]);
    const weekTicks = useMemo(() => ganttWeekTicks(viewStart, viewEnd), [viewStart, viewEnd]);
    const todayPct = useMemo(() => ganttTodayPct(viewStart, viewEnd), [viewStart, viewEnd]);
    const prevLabel = shiftUnit === 'range' ? 'Earlier range' : 'Previous month';
    const nextLabel = shiftUnit === 'range' ? 'Later range' : 'Next month';

    return (
        <>
            {/* Month labels + window controls */}
            <div className={cn('flex items-stretch h-8 border-b border-slate-800 bg-slate-800/30', rowClassName)}>
                <div className={cn('w-[200px] shrink-0 flex items-center gap-1', gutterClassName)}>
                    <Button aria-label={prevLabel} title={prevLabel} variant="ghost" size="icon"
                        onClick={() => onShift(-1)} className="h-6 w-6 text-slate-400 hover:text-white">
                        <ChevronLeft className="h-4 w-4" />
                    </Button>
                    <Button variant="ghost" size="sm" onClick={() => onCenter(new Date())}
                        title="Center on this month" className="h-6 px-2 text-[11px] text-slate-400 hover:text-white">
                        Today
                    </Button>
                    <Button aria-label={nextLabel} title={nextLabel} variant="ghost" size="icon"
                        onClick={() => onShift(1)} className="h-6 w-6 text-slate-400 hover:text-white">
                        <ChevronRight className="h-4 w-4" />
                    </Button>
                </div>
                <div className="relative flex-1">
                    {monthLabels.map(m => {
                        const centered = !!centeredMonth && isSameMonth(m.month, centeredMonth);
                        return (
                            <button key={m.label} type="button" onClick={() => onCenter(m.month)}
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

            {/* Week ticks + today line */}
            <div className={cn('flex items-stretch h-6 border-b border-slate-800/80 bg-slate-900/30', rowClassName)}>
                <div className={cn('w-[200px] shrink-0', gutterClassName)} />
                <div className="relative flex-1">
                    {weekTicks.map(w => (
                        <div key={w.date.toISOString()} className="absolute top-0 h-full border-l border-slate-700/30 flex items-center pl-1.5"
                            style={{ left: `${w.pct}%` }}>
                            {w.showLabel && <span className="text-[9px] text-slate-600 font-medium whitespace-nowrap">{format(w.date, 'MMM d')}</span>}
                        </div>
                    ))}
                    {todayPct !== null && (
                        <div className="absolute top-0 h-full w-0.5 bg-red-500 z-10" style={{ left: `${todayPct}%` }} />
                    )}
                </div>
            </div>
        </>
    );
}
