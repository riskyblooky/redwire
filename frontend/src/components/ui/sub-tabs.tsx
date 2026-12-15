'use client';

/**
 * Secondary tabs inside a page or tab (ATT&CK Findings / Test Cases, Activity
 * Feed / Log, Vault Secrets / Spray Tracker): one compact size everywhere.
 * The tone tints the active tab, usually the colour of the parent tab.
 */

import * as React from 'react';
import { TabsList, TabsTrigger } from '@/components/ui/tabs';
import { cn } from '@/lib/utils';

export type SubTabTone = 'primary' | 'red' | 'emerald' | 'orange' | 'amber' | 'blue' | 'cyan' | 'violet';

// Literal class strings so Tailwind generates them.
const TONE: Record<SubTabTone, string> = {
    primary: 'data-[state=active]:bg-primary/10 data-[state=active]:text-primary data-[state=active]:border-primary/30 hover:text-primary/80',
    red: 'data-[state=active]:bg-red-500/10 data-[state=active]:text-red-400 data-[state=active]:border-red-500/30 hover:text-red-400/80',
    emerald: 'data-[state=active]:bg-emerald-500/10 data-[state=active]:text-emerald-400 data-[state=active]:border-emerald-500/30 hover:text-emerald-400/80',
    orange: 'data-[state=active]:bg-orange-500/10 data-[state=active]:text-orange-400 data-[state=active]:border-orange-500/30 hover:text-orange-400/80',
    amber: 'data-[state=active]:bg-amber-500/10 data-[state=active]:text-amber-400 data-[state=active]:border-amber-500/30 hover:text-amber-400/80',
    blue: 'data-[state=active]:bg-blue-500/10 data-[state=active]:text-blue-400 data-[state=active]:border-blue-500/30 hover:text-blue-400/80',
    cyan: 'data-[state=active]:bg-cyan-500/10 data-[state=active]:text-cyan-400 data-[state=active]:border-cyan-500/30 hover:text-cyan-400/80',
    violet: 'data-[state=active]:bg-violet-500/10 data-[state=active]:text-violet-400 data-[state=active]:border-violet-500/30 hover:text-violet-400/80',
};

export const SUB_TAB_BADGE: Record<SubTabTone, string> = {
    primary: 'bg-primary/20 text-primary',
    red: 'bg-red-500/20 text-red-400',
    emerald: 'bg-emerald-500/20 text-emerald-400',
    orange: 'bg-orange-500/20 text-orange-400',
    amber: 'bg-amber-500/20 text-amber-400',
    blue: 'bg-blue-500/20 text-blue-400',
    cyan: 'bg-cyan-500/20 text-cyan-400',
    violet: 'bg-violet-500/20 text-violet-400',
};

export function SubTabsList({ className, ...props }: React.ComponentPropsWithoutRef<typeof TabsList>) {
    return (
        <TabsList
            className={cn('bg-slate-950/40 border border-slate-800/60 p-1 h-auto rounded-lg gap-0.5 w-fit flex-wrap justify-start', className)}
            {...props}
        />
    );
}

interface SubTabsTriggerProps extends React.ComponentPropsWithoutRef<typeof TabsTrigger> {
    tone?: SubTabTone;
    icon?: React.ComponentType<{ className?: string }>;
    /** Shown when given, including 0; pass undefined to hide it. */
    count?: number;
}

export function SubTabsTrigger({ tone = 'primary', icon: Icon, count, className, children, ...props }: SubTabsTriggerProps) {
    return (
        <TabsTrigger
            className={cn(
                'px-3 h-8 rounded-md text-xs font-semibold border border-transparent text-slate-400 transition-colors',
                TONE[tone],
                className,
            )}
            {...props}
        >
            {Icon && <Icon className="h-3.5 w-3.5 mr-1.5" />}
            {children}
            {count !== undefined && (
                <span className={cn('ml-1.5 rounded-full px-1.5 h-4 inline-flex items-center text-[10px]', SUB_TAB_BADGE[tone])}>
                    {count}
                </span>
            )}
        </TabsTrigger>
    );
}
