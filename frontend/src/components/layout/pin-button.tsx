'use client';

import { Pin, PinOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { DropdownMenuItem } from '@/components/ui/dropdown-menu';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { usePins } from '@/lib/hooks/use-ui-preferences';
import { canLinkRecord, recordPin, type RecordKind } from '@/lib/sidebar';
import { cn } from '@/lib/utils';

interface PinRecordProps {
    kind: RecordKind;
    id: string;
    label: string;
    /** Needed for notes, vault items and evidence (their link goes through it). */
    engagementId?: string | null;
    /** Shown as the pin's second line. */
    engagementName?: string | null;
}

/** Pin / unpin a record to the top of the sidebar. */
export function PinButton({ kind, id, label, engagementId, engagementName, className }: PinRecordProps & { className?: string }) {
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
                        disabled={!loaded || !canLinkRecord(kind, id, engagementId)}
                        onClick={() => toggle(recordPin(kind, id, label, { engagementId, engagementName }))}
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

/** The same toggle as a row-actions menu entry (vault tiles and rows). */
export function PinMenuItem({ kind, id, label, engagementId, engagementName, className }: PinRecordProps & { className?: string }) {
    const { isPinned, toggle, loaded } = usePins();
    const pinned = isPinned({ kind, key: id });
    const Icon = pinned ? PinOff : Pin;
    return (
        <DropdownMenuItem
            className={className}
            disabled={!loaded || !canLinkRecord(kind, id, engagementId)}
            onClick={() => toggle(recordPin(kind, id, label, { engagementId, engagementName }))}
        >
            <Icon className="h-4 w-4 mr-2" />
            {pinned ? 'Unpin from sidebar' : 'Pin to sidebar'}
        </DropdownMenuItem>
    );
}
