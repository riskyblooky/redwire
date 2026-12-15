'use client';

import { Pin } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { usePins } from '@/lib/hooks/use-ui-preferences';
import { recordHref, type RecordKind } from '@/lib/sidebar';
import { cn } from '@/lib/utils';

/** Pin / unpin a record to the top of the sidebar. */
export function PinButton({ kind, id, label, className }: { kind: RecordKind; id: string; label: string; className?: string }) {
    const { isPinned, toggle, loaded } = usePins();
    const pinned = isPinned({ kind, key: id });
    const text = pinned ? 'Unpin from sidebar' : 'Pin to sidebar';
    return (
        <TooltipProvider delayDuration={300}>
            <Tooltip>
                <TooltipTrigger asChild>
                    <Button
                        aria-label={text}
                        aria-pressed={pinned}
                        variant="ghost"
                        size="icon"
                        disabled={!loaded}
                        onClick={() => toggle({ kind, key: id, label, href: recordHref(kind, id) })}
                        className={cn('h-8 w-8', pinned ? 'text-primary hover:text-primary' : 'text-slate-500 hover:text-white', className)}
                    >
                        <Pin className={cn('h-4 w-4', pinned && 'fill-current')} />
                    </Button>
                </TooltipTrigger>
                <TooltipContent>{text}</TooltipContent>
            </Tooltip>
        </TooltipProvider>
    );
}
