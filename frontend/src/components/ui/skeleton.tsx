import { cn } from '@/lib/utils';

/** A placeholder block shown while content loads (size it with className). */
export function Skeleton({ className }: { className?: string }) {
    return <div aria-hidden className={cn('animate-pulse rounded-lg border border-slate-800 bg-slate-900/50', className)} />;
}
