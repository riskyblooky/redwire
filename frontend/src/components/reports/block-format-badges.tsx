'use client';

import { FORMAT_LABELS, missingFormats } from '@/lib/report-blocks';
import type { ReportBlockKind } from '@/lib/hooks/use-report-blocks';
import { cn } from '@/lib/utils';

/** Small badges for the formats that leave a block out ("PDF only", or
 *  "No Word" / "No Markdown"...). Nothing when every format prints it.
 *  `compact`: one badge ("No Word, Markdown"), for narrow rows. */
export function BlockFormatBadges({ block, className, compact }: { block: Pick<ReportBlockKind, 'formats'>; className?: string; compact?: boolean }) {
    const missing = missingFormats(block);
    if (!missing.length) return null;
    const printedIn = block.formats.map(f => FORMAT_LABELS[f] ?? f).join(', ');
    const title = `Printed only in: ${printedIn}. Other formats leave it out (the pre-flight check says so).`;
    const pdfOnly = block.formats.length === 1 && block.formats[0] === 'pdf';
    const labels = pdfOnly ? ['PDF only']
        : compact ? [`No ${missing.map(f => FORMAT_LABELS[f] ?? f).join(', ')}`]
            : missing.map(f => `No ${FORMAT_LABELS[f] ?? f}`);
    return (
        <span className={cn('inline-flex gap-1 min-w-0', compact ? 'overflow-hidden' : 'flex-wrap', className)} title={title}>
            {labels.map(l => (
                <span key={l} className={cn('rounded border border-border bg-secondary/60 px-1 py-px text-[10px] leading-4 text-muted-foreground whitespace-nowrap',
                    compact && 'truncate')}>
                    {l}
                </span>
            ))}
        </span>
    );
}
