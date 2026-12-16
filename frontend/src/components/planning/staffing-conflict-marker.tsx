'use client';

/**
 * The staffing-conflict marker on a Planning row: an icon whose tooltip lists
 * each conflict (who, the OOO block or the other engagement, and the
 * overlapping days). Conflicts come from lib/staffing-conflicts.
 */
import { UserX } from 'lucide-react';
import { format, parseISO } from 'date-fns';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { groupConflictsByUser, type StaffingConflict } from '@/lib/staffing-conflicts';
import { pluralize } from '@/lib/utils';

const day = (iso: string) => format(parseISO(iso), 'MMM d');

export function conflictDates(c: StaffingConflict): string {
    if (!c.end) return `from ${day(c.start)} (ongoing)`;
    const span = c.start === c.end ? day(c.start) : `${day(c.start)} – ${day(c.end)}`;
    return `${span} (${c.days} ${pluralize(c.days ?? 0, 'day')})`;
}

export function StaffingConflictMarker({ conflicts }: { conflicts: StaffingConflict[] }) {
    if (conflicts.length === 0) return null;
    const label = `${conflicts.length} staffing ${pluralize(conflicts.length, 'conflict')}`;
    return (
        <Tooltip>
            <TooltipTrigger asChild>
                <span
                    className="inline-flex items-center shrink-0"
                    tabIndex={0}
                    aria-label={label}
                    onClick={e => e.stopPropagation()}
                >
                    <UserX className="h-3 w-3 text-amber-400" />
                </span>
            </TooltipTrigger>
            <TooltipContent side="top" className="bg-popover border-border text-xs max-w-sm">
                <div className="font-medium text-amber-400 mb-1">{label}</div>
                <div className="space-y-1.5">
                    {groupConflictsByUser(conflicts).map(({ userId, name, items }) => (
                        <div key={userId}>
                            <div className="font-medium text-foreground">{name}</div>
                            <ul className="space-y-0.5">
                                {items.map((c, i) => (
                                    <li key={i} className="text-muted-foreground">
                                        {c.kind === 'ooo'
                                            ? <>Out of office{c.ooo_title ? <> ({c.ooo_title})</> : null}</>
                                            : <>Also on <span className="text-foreground">{c.other_engagement_name}</span></>}
                                        {' · '}{conflictDates(c)}
                                    </li>
                                ))}
                            </ul>
                        </div>
                    ))}
                </div>
            </TooltipContent>
        </Tooltip>
    );
}
