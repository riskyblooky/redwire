'use client';

/**
 * band-row.tsx — one lane of all-day bands over a row of day columns
 * (Month week rows, the Work Week). Each band is a single bar spanning the
 * days it covers; an end cut off by the row's edge is squared off.
 */

import { TreePalm, CalendarDays } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { Band } from '@/lib/calendar-bands';
import type { FeedItem } from '@/lib/hooks/use-calendar';

export const OOO_TILE = 'bg-red-500/10 border-red-500/20 text-red-400 border-l-red-500';
export const EVENT_TILE = 'bg-blue-500/10 border-blue-500/20 text-blue-400 border-l-blue-500';

interface BandRowProps {
    lane: Band[];
    columns: number;
    onSelect: (item: FeedItem) => void;
}

export function BandRow({ lane, columns, onSelect }: BandRowProps) {
    return (
        <div className="grid gap-x-0 px-1" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
            {lane.map(band => {
                const isOoo = band.item.type === 'ooo';
                const Icon = isOoo ? TreePalm : CalendarDays;
                return (
                    <button
                        key={band.item.id}
                        type="button"
                        onClick={e => { e.stopPropagation(); onSelect(band.item); }}
                        title={`${band.item.title} (all day)`}
                        style={{ gridRow: 1, gridColumn: `${band.col + 1} / span ${band.span}` }}
                        className={cn(
                            'pointer-events-auto mx-0.5 flex items-center gap-1.5 border border-l-[3px] px-1.5 py-0.5 text-[10px] font-bold text-left hover:brightness-125 transition-all',
                            isOoo ? OOO_TILE : EVENT_TILE,
                            band.continuesBefore ? 'rounded-l-none border-l-0 ml-0' : 'rounded-l-md',
                            band.continuesAfter ? 'rounded-r-none mr-0' : 'rounded-r-md',
                        )}
                    >
                        <Icon className="h-2.5 w-2.5 shrink-0" />
                        <span className="truncate">{band.item.title}</span>
                    </button>
                );
            })}
        </div>
    );
}
