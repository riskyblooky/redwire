'use client';

/**
 * List + detail split view. On wide screens the selected record's detail
 * sits in a sticky pane to the right of the list; below the breakpoint it
 * falls back to a modal. A detail component renders its content once
 * inside `DetailShell` and uses `DetailHeader` / `DetailTitle` /
 * `DetailDescription`, which become the dialog's parts or plain elements
 * depending on where it is shown.
 *
 *   <SplitView detail={id && <ThingDetail id={id} onClose={...} />}>
 *       {list}
 *   </SplitView>
 */

import { createContext, useContext, useEffect, useSyncExternalStore, type ReactNode } from 'react';
import { X } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

/** Wide enough for a list and a ~460px pane beside the sidebar. */
const SPLIT_QUERY = '(min-width: 1280px)';

function subscribe(cb: () => void) {
    const mq = window.matchMedia(SPLIT_QUERY);
    mq.addEventListener('change', cb);
    return () => mq.removeEventListener('change', cb);
}

/** True when the split pane layout is in use (client only; false on the server). */
export function useSplitLayout(): boolean {
    return useSyncExternalStore(subscribe, () => window.matchMedia(SPLIT_QUERY).matches, () => false);
}

const InPane = createContext(false);

export function SplitView({ detail, children }: { detail: ReactNode; children: ReactNode }) {
    const split = useSplitLayout();
    if (!detail) return <>{children}</>;
    if (!split) return <>{children}{detail}</>;
    return (
        <div className="grid grid-cols-[minmax(0,1fr)_minmax(380px,38%)] gap-4 items-start">
            <div className="min-w-0">{children}</div>
            <InPane.Provider value>{detail}</InPane.Provider>
        </div>
    );
}

/** The detail's frame: a sticky pane inside `SplitView` on wide screens, else a dialog. */
export function DetailShell({
    onClose,
    label,
    dialogClassName,
    children,
    after,
}: {
    onClose: () => void;
    /** Accessible name of the pane (the dialog takes its title instead). */
    label: string;
    dialogClassName?: string;
    children: ReactNode;
    /** Rendered next to the frame (confirm dialogs and the like). */
    after?: ReactNode;
}) {
    const inPane = useContext(InPane);

    // Escape closes the pane, unless a dialog or menu above it handles it.
    useEffect(() => {
        if (!inPane) return;
        const onKey = (e: KeyboardEvent) => {
            if (e.key !== 'Escape' || e.defaultPrevented) return;
            if (document.querySelector('[role="dialog"], [role="menu"], [role="listbox"]')) return;
            onClose();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [inPane, onClose]);

    if (inPane) {
        return (
            <aside aria-label={label}
                className="sticky top-4 relative flex flex-col max-h-[calc(100vh-6rem)] rounded-lg border border-slate-800 bg-card text-white p-5 gap-4">
                <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close details" title="Close (Esc)"
                    className="absolute right-3 top-3 h-7 w-7 text-slate-400 hover:text-white">
                    <X className="h-4 w-4" />
                </Button>
                {children}
                {after}
            </aside>
        );
    }
    return (
        <Dialog open onOpenChange={o => { if (!o) onClose(); }}>
            <DialogContent className={cn('bg-slate-900 border-slate-700 text-white', dialogClassName)}>
                {children}
            </DialogContent>
            {after}
        </Dialog>
    );
}

export function DetailHeader({ className, children }: { className?: string; children: ReactNode }) {
    const inPane = useContext(InPane);
    if (inPane) return <div className={cn('flex flex-col space-y-1.5 pr-8', className)}>{children}</div>;
    return <DialogHeader className={className}>{children}</DialogHeader>;
}

export function DetailTitle({ className, children }: { className?: string; children: ReactNode }) {
    const inPane = useContext(InPane);
    if (inPane) return <h2 className={cn('text-lg font-semibold leading-none tracking-tight', className)}>{children}</h2>;
    return <DialogTitle className={className}>{children}</DialogTitle>;
}

export function DetailDescription({ className, children }: { className?: string; children: ReactNode }) {
    const inPane = useContext(InPane);
    if (inPane) return <p className={cn('text-sm text-muted-foreground', className)}>{children}</p>;
    return <DialogDescription className={className}>{children}</DialogDescription>;
}
