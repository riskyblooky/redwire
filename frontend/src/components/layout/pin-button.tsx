'use client';

import { useCallback, useRef } from 'react';
import { Pin, PinOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { DropdownMenuItem } from '@/components/ui/dropdown-menu';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { usePins } from '@/lib/hooks/use-ui-preferences';
import { useEngagement } from '@/lib/hooks/use-engagements';
import { useRegisterCurrentRecord } from '@/lib/current-record';
import { canLinkRecord, recordPin, type RecordKind } from '@/lib/sidebar';
import { cn } from '@/lib/utils';

export interface PinRecordProps {
    kind: RecordKind;
    id: string;
    label: string;
    /** Needed for notes, vault items, evidence and cleanup artifacts (their link goes through it). */
    engagementId?: string | null;
    /** Shown as the pin's second line. Left out (undefined) in a menu item,
     *  it's looked up from ``engagementId``. */
    engagementName?: string | null;
}

/** Pin / unpin a record to the top of the sidebar. A record page's button
 *  also names the page's record for the command palette's "Pin this page"
 *  (lib/current-record.ts); a button on a list row passes ``register={false}``. */
export function PinButton({ kind, id, label, engagementId, engagementName, className, iconClassName, register = true }: PinRecordProps & {
    className?: string; iconClassName?: string; register?: boolean;
}) {
    const { isPinned, toggle, loaded } = usePins();
    const pinned = isPinned({ kind, key: id });
    const text = pinned ? 'Unpin from sidebar' : 'Pin to sidebar';
    const linkable = canLinkRecord(kind, id, engagementId);
    const ref = useRef<HTMLButtonElement>(null);
    const anchor = useCallback(() => ref.current, []);
    useRegisterCurrentRecord(register && linkable ? { kind, id, label, engagementId, engagementName } : null, anchor);
    return (
        <TooltipProvider delayDuration={300}>
            <Tooltip>
                <TooltipTrigger asChild>
                    <Button
                        ref={ref}
                        aria-label={text}
                        aria-pressed={pinned}
                        variant="ghost"
                        size="icon"
                        disabled={!loaded || !linkable}
                        onClick={(e) => { e.stopPropagation(); toggle(recordPin(kind, id, label, { engagementId, engagementName })); }}
                        // Enter / Space press the button, not a clickable row around it
                        // (other keys must reach the document: the palette's hotkeys).
                        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') e.stopPropagation(); }}
                        className={cn('h-8 w-8', pinned ? 'text-primary hover:text-primary' : 'text-slate-500 hover:text-white', className)}
                    >
                        <Pin className={cn('h-4 w-4', pinned && 'fill-current', iconClassName)} />
                    </Button>
                </TooltipTrigger>
                <TooltipContent>{text}</TooltipContent>
            </Tooltip>
        </TooltipProvider>
    );
}

/** The same toggle as a row-actions menu entry (RowActionsMenu's ``pin``,
 *  the engagement tabs' row menus). Mounted only while the menu is open, so
 *  the engagement lookup for a missing ``engagementName`` costs nothing per row. */
export function PinMenuItem({ kind, id, label, engagementId, engagementName, className }: PinRecordProps & { className?: string }) {
    const { isPinned, toggle, loaded } = usePins();
    const pinned = isPinned({ kind, key: id });
    const Icon = pinned ? PinOff : Pin;
    const lookup = engagementName === undefined && kind !== 'engagement' ? engagementId || '' : '';
    const { data: engagement } = useEngagement(lookup);
    const name = engagementName === undefined ? engagement?.name : engagementName;
    return (
        <DropdownMenuItem
            className={className}
            disabled={!loaded || !canLinkRecord(kind, id, engagementId)}
            // The row behind (a portal still bubbles through React) opens the record on click.
            onClick={(e) => { e.stopPropagation(); toggle(recordPin(kind, id, label, { engagementId, engagementName: name })); }}
        >
            <Icon className="h-4 w-4 mr-2" />
            {pinned ? 'Unpin from sidebar' : 'Pin to sidebar'}
        </DropdownMenuItem>
    );
}
