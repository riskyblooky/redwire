'use client';

import { Badge } from '@/components/ui/badge';
import { templateStatusStyle } from '@/lib/template-status';
import { useTemplateWorkflow } from '@/lib/hooks/use-template-workflow';
import type { TemplateStatus } from '@/lib/types';
import { cn } from '@/lib/utils';

/** A template / runbook status in its configured name and colour. */
export function TemplateStatusBadge({ status, className }: { status: TemplateStatus; className?: string }) {
    const { statuses } = useTemplateWorkflow();
    const s = statuses[status];
    if (!s) return null;
    return (
        <Badge variant="outline" className={cn('border text-[10px] uppercase tracking-wider', className)} style={templateStatusStyle(s.color)}>
            {s.label}
        </Badge>
    );
}
