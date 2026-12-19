'use client';

/**
 * The ⋮ menu at the end of a list row (engagement tabs, global lists): one
 * look everywhere. Clicks inside never reach the row, whose own click opens
 * the record. Items with `hidden` are left out; no visible items, no menu.
 * `pin` adds "Pin to sidebar" / "Unpin from sidebar" for the row's record,
 * above the destructive group.
 */

import type { LucideIcon } from 'lucide-react';
import { MoreVertical } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
    DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { PinMenuItem, type PinRecordProps } from '@/components/layout/pin-button';
import { cn } from '@/lib/utils';

export interface RowAction {
    label: string;
    icon?: LucideIcon;
    onSelect: () => void;
    destructive?: boolean;
    hidden?: boolean;
    disabled?: boolean;
}

export function RowActionsMenu({ actions, label = 'More actions', pin }: { actions: RowAction[]; label?: string; pin?: PinRecordProps }) {
    const visible = actions.filter((a) => !a.hidden);
    if (visible.length === 0 && !pin) return null;
    const plain = visible.filter((a) => !a.destructive);
    const destructive = visible.filter((a) => a.destructive);
    const item = (a: RowAction) => {
        const Icon = a.icon;
        return (
            <DropdownMenuItem
                key={a.label}
                disabled={a.disabled}
                className={cn(a.destructive
                    ? 'text-red-400 focus:bg-red-500/10 focus:text-red-400'
                    : 'text-slate-300 focus:bg-slate-800/50 focus:text-white')}
                // Run the action after the menu has closed. A dialog opened while
                // the (modal) menu is still unmounting leaves Radix's
                // `pointer-events: none` on <body> once the dialog closes, and the
                // whole page stops taking clicks.
                onClick={(e) => { e.stopPropagation(); setTimeout(a.onSelect, 0); }}
            >
                {Icon && <Icon className="h-4 w-4 mr-2" />}
                {a.label}
            </DropdownMenuItem>
        );
    };
    return (
        <DropdownMenu>
            <DropdownMenuTrigger asChild>
                <Button aria-label={label} variant="ghost" size="icon"
                    className="h-8 w-8 text-slate-500 hover:text-white"
                    onClick={(e) => e.stopPropagation()}
                    onKeyDown={(e) => e.stopPropagation()}>
                    <MoreVertical className="h-4 w-4" />
                </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent className="bg-slate-900 border-slate-800 text-white" align="end"
                onClick={(e) => e.stopPropagation()}>
                {plain.map(item)}
                {pin && <PinMenuItem {...pin} className="text-slate-300 focus:bg-slate-800/50 focus:text-white" />}
                {(plain.length > 0 || pin) && destructive.length > 0 && <DropdownMenuSeparator className="bg-slate-800" />}
                {destructive.map(item)}
            </DropdownMenuContent>
        </DropdownMenu>
    );
}
