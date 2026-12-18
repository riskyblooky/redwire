'use client';

import { TableRowsSkeleton } from '@/components/ui/skeletons';

// Measured heights (px) of the loaded servers / domains lists: a card (96,
// 12 apart), a table row and header, the table box's border, and the empty
// state card.
const CARD_H = 96;
const CARD_GAP = 12;
const ROW_H = 57;
const HEAD_H = 48;
const EMPTY_H = 238;

/**
 * Placeholder for the Infrastructure page's servers or domains list, in the
 * view the list will draw (cards or table), `rows` rows tall. `rowHeight` is
 * the table's remembered average row height (useExpectedRows), if any.
 */
export function InfraListSkeleton({ view, rows, rowHeight, label }: {
    view: string;
    rows: number;
    rowHeight: number | null;
    label: string;
}) {
    if (view === 'table') {
        return (
            <div className={rows > 0 ? 'rounded-lg border border-transparent' : undefined}>
                <TableRowsSkeleton rows={rows} rowHeight={rowHeight ?? ROW_H} headerHeight={HEAD_H} emptyHeight={EMPTY_H} label={label} />
            </div>
        );
    }
    return <TableRowsSkeleton rows={rows} header={false} rowHeight={CARD_H} gap={CARD_GAP} rowClassName="rounded-xl" emptyHeight={EMPTY_H} label={label} />;
}
