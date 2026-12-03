'use client';

/**
 * The finding status picker (finding page and detail sheet): the configured
 * statuses in their configured order, each with its colour and a role icon.
 * `size="sm"` is the compact pill in the sheet header.
 */

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useFindingStatuses } from '@/lib/hooks/use-finding-statuses';
import { cn } from '@/lib/utils';

export function FindingStatusSelect({ value, onChange, disabled, size = 'md', className }: {
    value: string;
    onChange: (status: string) => void;
    disabled?: boolean;
    size?: 'sm' | 'md';
    className?: string;
}) {
    const statuses = useFindingStatuses();
    const Current = statuses.icon(value);
    const sm = size === 'sm';
    return (
        <Select value={value} onValueChange={onChange} disabled={disabled}>
            <SelectTrigger
                aria-label="Finding status"
                style={statuses.badgeStyle(value)}
                className={cn(
                    sm
                        ? 'h-6 w-auto gap-1.5 px-2 py-0 text-[10px] font-bold uppercase tracking-wider border rounded-md [&>svg]:h-3 [&>svg]:w-3 [&>svg]:opacity-60'
                        : 'w-full h-10 text-xs font-semibold tracking-wide',
                    disabled && 'opacity-60 cursor-not-allowed',
                    className,
                )}
            >
                <SelectValue>
                    <span className={cn('flex items-center', sm ? 'gap-1.5' : 'gap-2')}>
                        <Current className={sm ? 'h-3 w-3' : 'h-3.5 w-3.5'} />
                        <span className={sm ? undefined : 'uppercase tracking-wider'}>{statuses.label(value)}</span>
                    </span>
                </SelectValue>
            </SelectTrigger>
            <SelectContent>
                {statuses.list.map(s => {
                    const Icon = statuses.icon(s.key);
                    return (
                        <SelectItem key={s.key} value={s.key} className="text-xs font-semibold">
                            <span className="flex items-center gap-2">
                                <Icon className="h-3.5 w-3.5" style={{ color: s.color }} />
                                <span className="uppercase tracking-wider">{s.label}</span>
                            </span>
                        </SelectItem>
                    );
                })}
            </SelectContent>
        </Select>
    );
}
