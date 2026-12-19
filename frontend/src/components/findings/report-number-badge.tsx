'use client';

import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { formatDate } from '@/lib/dates';
import { cn } from '@/lib/utils';
import type { Finding } from '@/lib/hooks/use-findings';

/** "F03" for report number 3 (reports pad to the widest number, at least two digits). */
export function findingRef(n: number): string {
    return `F${String(n).padStart(2, '0')}`;
}

/** The finding's permanent report number, once a report holding it was
 *  issued (backend utils/report_issue.py). Nothing before that: until then
 *  its number is only its place in the next report. */
export function ReportNumberBadge({ finding, className }: {
    finding: Pick<Finding, 'report_number' | 'report_number_frozen_at' | 'report_number_frozen_in'>;
    className?: string;
}) {
    if (finding.report_number == null) return null;
    const where = finding.report_number_frozen_in ? `“${finding.report_number_frozen_in}”` : 'a report';
    const when = finding.report_number_frozen_at ? ` on ${formatDate(finding.report_number_frozen_at)}` : '';
    const text = `Report number, fixed when ${where} was issued${when}.`;
    return (
        <TooltipProvider delayDuration={300}>
            <Tooltip>
                <TooltipTrigger asChild>
                    <Badge variant="outline" tabIndex={0} aria-label={`${findingRef(finding.report_number)}: ${text}`}
                        className={cn('font-mono text-[10px] h-5 px-1.5 border-slate-600 text-slate-300 bg-slate-800/60 cursor-default', className)}>
                        {findingRef(finding.report_number)}
                    </Badge>
                </TooltipTrigger>
                <TooltipContent side="bottom" className="max-w-xs">{text}</TooltipContent>
            </Tooltip>
        </TooltipProvider>
    );
}
