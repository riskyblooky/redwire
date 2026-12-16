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

/**
 * `count` labels the icon; the entries are only built when the tooltip opens
 * (`load`), so a page of rows with hundreds of conflicts each stays cheap.
 */
export function StaffingConflictMarker({ count, load }: { count: number; load: () => StaffingConflict[] }) {
    if (count === 0) return null;
    const label = `${count} staffing ${pluralize(count, 'conflict')}`;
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
                <ConflictList conflicts={load()} />
            </TooltipContent>
        </Tooltip>
    );
}

/** Long lists stop after a few people; the inspector has the full list. */
const MAX_PEOPLE = 8;

function ConflictList({ conflicts }: { conflicts: StaffingConflict[] }) {
    const people = groupConflictsByUser(conflicts);
    return (
        <div className="space-y-1.5">
            {people.slice(0, MAX_PEOPLE).map(({ userId, name, items }) => (
                <div key={userId}>
                    <div className="font-medium text-foreground">{name}</div>
                    <ul className="space-y-0.5">
                        {items.slice(0, 4).map((c, i) => (
                            <li key={i} className="text-muted-foreground">
                                {c.kind === 'ooo'
                                    ? <>Out of office{c.ooo_title ? <> ({c.ooo_title})</> : null}</>
                                    : <>Also on <span className="text-foreground">{c.other_engagement_name}</span></>}
                                {' · '}{conflictDates(c)}
                            </li>
                        ))}
                        {items.length > 4 && <li className="text-muted-foreground italic">+{items.length - 4} more</li>}
                    </ul>
                </div>
            ))}
            {people.length > MAX_PEOPLE && (
                <div className="text-muted-foreground italic">
                    +{people.length - MAX_PEOPLE} more {pluralize(people.length - MAX_PEOPLE, 'person', 'people')} · select the engagement for the full list
                </div>
            )}
        </div>
    );
}
