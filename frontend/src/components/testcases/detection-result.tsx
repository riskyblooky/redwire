'use client';

/**
 * Detection result picker and badge (test case page, edit page, detail sheet,
 * table): the configured results in their configured order and colours.
 */

import { Eye, EyeOff, CircleDashed, ScanEye } from 'lucide-react';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import type { DetectionOutcome } from '@/lib/detection-result';
import { useDetectionResults } from '@/lib/hooks/use-detection-results';
import { cn } from '@/lib/utils';

const OUTCOME_ICON: Record<DetectionOutcome, typeof Eye> = {
    detected: Eye,
    partial: ScanEye,
    missed: EyeOff,
    not_assessed: CircleDashed,
};

export function DetectionResultBadge({ value, className }: { value: string | null | undefined; className?: string }) {
    const results = useDetectionResults();
    const Icon = OUTCOME_ICON[results.outcome(value)];
    return (
        <span
            style={results.badgeStyle(value)}
            className={cn('inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider whitespace-nowrap', className)}
        >
            <Icon className="h-3 w-3" />
            {results.label(value)}
        </span>
    );
}

export function DetectionResultSelect({ value, onChange, disabled, size = 'md', className }: {
    value: string | null | undefined;
    onChange: (key: string) => void;
    disabled?: boolean;
    size?: 'sm' | 'md';
    className?: string;
}) {
    const results = useDetectionResults();
    const current = results.get(value)?.key ?? value ?? '';
    const Current = OUTCOME_ICON[results.outcome(value)];
    const sm = size === 'sm';
    return (
        <Select value={current} onValueChange={onChange} disabled={disabled}>
            <SelectTrigger
                aria-label="Detection result"
                style={results.badgeStyle(value)}
                className={cn(
                    sm
                        ? 'h-6 w-auto gap-1.5 px-2 py-0 text-[10px] font-bold uppercase tracking-wider whitespace-nowrap border rounded-md [&>svg]:h-3 [&>svg]:w-3 [&>svg]:opacity-60'
                        : 'w-full h-10 text-xs font-semibold tracking-wide',
                    disabled && 'opacity-60 cursor-not-allowed',
                    className,
                )}
            >
                <SelectValue>
                    <span className={cn('flex items-center', sm ? 'gap-1.5' : 'gap-2')}>
                        <Current className={sm ? 'h-3 w-3' : 'h-3.5 w-3.5'} />
                        <span className="uppercase tracking-wider">{results.label(value)}</span>
                    </span>
                </SelectValue>
            </SelectTrigger>
            <SelectContent>
                {results.list.map(r => {
                    const Icon = OUTCOME_ICON[r.outcome];
                    return (
                        <SelectItem key={r.key} value={r.key} className="text-xs font-semibold">
                            <span className="flex items-center gap-2">
                                <Icon className="h-3.5 w-3.5" style={{ color: r.color }} />
                                <span className="uppercase tracking-wider">{r.label}</span>
                            </span>
                        </SelectItem>
                    );
                })}
            </SelectContent>
        </Select>
    );
}
