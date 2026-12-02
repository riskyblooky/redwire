import { Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';

const SIZE = {
    xs: 'h-3 w-3',
    sm: 'h-3.5 w-3.5',
    md: 'h-4 w-4',
    lg: 'h-6 w-6',
    xl: 'h-8 w-8',
} as const;

export type SpinnerSize = keyof typeof SIZE;

/**
 * The loading indicator. Decorative by default (inside a button that already
 * says what it's doing); pass `label` when it stands alone, so screen readers
 * announce it. RedWireSpinner is for the full-page boot screen only.
 */
export function Spinner({ size = 'md', className, label }: { size?: SpinnerSize; className?: string; label?: string }) {
    return (
        <Loader2
            className={cn(SIZE[size], 'animate-spin', className)}
            {...(label ? { role: 'status', 'aria-label': label } : { 'aria-hidden': true })}
        />
    );
}
