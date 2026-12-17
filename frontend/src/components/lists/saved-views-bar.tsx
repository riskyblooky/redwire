'use client';

/**
 * Saved views on a global list page: the pinned views as chips, a "Views"
 * menu with every view of this list (open, pin / unpin, rename, replace with
 * the current filters, delete), and "Save view". A view is the list's URL
 * query string; opening one navigates to it, and the page's URL parsing
 * validates it like any other link.
 */

import { useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { toast } from 'sonner';
import { Bookmark, BookmarkPlus, ChevronDown, Pencil, Pin, PinOff, RefreshCw, Trash2, ExternalLink } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import {
    Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import {
    DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator,
    DropdownMenuSub, DropdownMenuSubContent, DropdownMenuSubTrigger, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { getErrorMessage } from '@/lib/api';
import { cn } from '@/lib/utils';
import { LIST_LABELS, sameQuery, savedViewQuery, type ListResource } from '@/lib/list-filters';
import {
    savedViewHref, useCreateSavedView, useDeleteSavedView, useSavedViews, useUpdateSavedView, type SavedView,
} from '@/lib/hooks/use-saved-views';
import { afterMenuClose } from '@/lib/after-menu-close';

const NAME_MAX = 100;

type DialogState = { mode: 'create' } | { mode: 'rename'; view: SavedView } | null;

export function SavedViewsBar({ resource, explicit }: {
    resource: ListResource;
    /** State saved with the view even when the URL leaves it out because it
     *  equals this browser's default (sort, direction, "show proposed"). */
    explicit?: Record<string, string | undefined>;
}) {
    const search = useSearchParams();
    const urlQuery = savedViewQuery(search.toString());
    const current = savedViewQuery(search.toString(), explicit);
    const { data: views = [] } = useSavedViews(resource);
    const create = useCreateSavedView();
    const update = useUpdateSavedView();
    const remove = useDeleteSavedView();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const [dialog, setDialog] = useState<DialogState>(null);
    const [name, setName] = useState('');
    const [pinned, setPinned] = useState(true);

    const pinnedViews = views.filter((v) => v.pinned);
    // A view saved before the explicit keys matches the bare URL.
    const activeId = views.find((v) => sameQuery(v.query, current) || sameQuery(v.query, urlQuery))?.id;

    const openCreate = () => { setName(''); setPinned(true); setDialog({ mode: 'create' }); };
    const openRename = (view: SavedView) => { setName(view.name); setDialog({ mode: 'rename', view }); };

    const submit = async () => {
        const trimmed = name.trim();
        if (!trimmed || !dialog) return;
        try {
            if (dialog.mode === 'create') {
                await create.mutateAsync({ resource, name: trimmed, query: current, pinned });
                toast.success(`Saved view "${trimmed}"`);
            } else {
                await update.mutateAsync({ id: dialog.view.id, name: trimmed });
                toast.success('View renamed');
            }
            setDialog(null);
        } catch (e) {
            toast.error(getErrorMessage(e, 'Could not save the view'));
        }
    };

    const setPin = async (view: SavedView, on: boolean) => {
        try {
            await update.mutateAsync({ id: view.id, pinned: on });
        } catch (e) {
            toast.error(getErrorMessage(e, 'Could not update the view'));
        }
    };

    const replaceFilters = async (view: SavedView) => {
        try {
            await update.mutateAsync({ id: view.id, query: current });
            toast.success(`"${view.name}" now uses the current filters`);
        } catch (e) {
            toast.error(getErrorMessage(e, 'Could not update the view'));
        }
    };

    const del = async (view: SavedView) => {
        const ok = await confirm({ title: 'Delete View', description: `Delete the saved view "${view.name}"? The list itself is not affected.` });
        if (ok !== true) return;
        try {
            await remove.mutateAsync(view.id);
            toast.success('View deleted');
        } catch (e) {
            toast.error(getErrorMessage(e, 'Could not delete the view'));
        }
    };

    const busy = create.isPending || update.isPending;

    return (
        <div className="flex flex-wrap items-center gap-2">
            {pinnedViews.map((v) => (
                <Link
                    key={v.id}
                    href={savedViewHref(v)}
                    aria-current={v.id === activeId ? 'page' : undefined}
                    className={cn(
                        'inline-flex h-7 items-center gap-1.5 rounded-full border px-3 text-xs transition-colors',
                        'focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring',
                        v.id === activeId
                            ? 'border-primary/60 bg-primary/15 text-foreground'
                            : 'border-border bg-secondary text-muted-foreground hover:bg-accent hover:text-foreground',
                    )}
                >
                    <Bookmark className="h-3 w-3" />
                    {v.name}
                </Link>
            ))}

            <DropdownMenu>
                <DropdownMenuTrigger asChild>
                    <Button variant="outline" size="sm" className="h-7 text-xs border-border text-muted-foreground hover:bg-accent hover:text-foreground">
                        Views{views.length ? ` (${views.length})` : ''}
                        <ChevronDown className="h-3 w-3 ml-1" />
                    </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" className="w-64">
                    <DropdownMenuLabel className="text-xs text-muted-foreground">Saved {LIST_LABELS[resource].toLowerCase()} views</DropdownMenuLabel>
                    {views.length === 0 && (
                        <div className="px-2 py-2 text-xs text-muted-foreground">No saved views yet. Set some filters and save them.</div>
                    )}
                    {views.map((v) => (
                        <DropdownMenuSub key={v.id}>
                            <DropdownMenuSubTrigger className="text-sm">
                                {v.pinned ? <Pin className="h-3.5 w-3.5 mr-2 text-primary" /> : <Bookmark className="h-3.5 w-3.5 mr-2 text-muted-foreground" />}
                                <span className={cn('truncate', v.id === activeId && 'font-medium')}>{v.name}</span>
                            </DropdownMenuSubTrigger>
                            <DropdownMenuSubContent className="w-56">
                                <DropdownMenuItem asChild>
                                    <Link href={savedViewHref(v)}><ExternalLink className="h-3.5 w-3.5 mr-2" />Open</Link>
                                </DropdownMenuItem>
                                <DropdownMenuItem onSelect={() => { void setPin(v, !v.pinned); }}>
                                    {v.pinned ? <><PinOff className="h-3.5 w-3.5 mr-2" />Unpin</> : <><Pin className="h-3.5 w-3.5 mr-2" />Pin above the filters</>}
                                </DropdownMenuItem>
                                <DropdownMenuItem onSelect={() => afterMenuClose(() => openRename(v))}>
                                    <Pencil className="h-3.5 w-3.5 mr-2" />Rename…
                                </DropdownMenuItem>
                                <DropdownMenuItem onSelect={() => { void replaceFilters(v); }} disabled={sameQuery(v.query, current)}>
                                    <RefreshCw className="h-3.5 w-3.5 mr-2" />Use current filters
                                </DropdownMenuItem>
                                <DropdownMenuSeparator />
                                <DropdownMenuItem onSelect={() => afterMenuClose(() => { void del(v); })} className="text-destructive focus:text-destructive">
                                    <Trash2 className="h-3.5 w-3.5 mr-2" />Delete
                                </DropdownMenuItem>
                            </DropdownMenuSubContent>
                        </DropdownMenuSub>
                    ))}
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onSelect={() => afterMenuClose(openCreate)}>
                        <BookmarkPlus className="h-3.5 w-3.5 mr-2" />Save current view…
                    </DropdownMenuItem>
                </DropdownMenuContent>
            </DropdownMenu>

            <Button variant="ghost" size="sm" onClick={openCreate}
                className="h-7 text-xs text-muted-foreground hover:bg-accent hover:text-foreground">
                <BookmarkPlus className="h-3.5 w-3.5 mr-1.5" />
                Save view
            </Button>

            <Dialog open={dialog !== null} onOpenChange={(o) => { if (!o) setDialog(null); }}>
                <DialogContent className="sm:max-w-md">
                    <form onSubmit={(e) => { e.preventDefault(); void submit(); }}>
                        <DialogHeader>
                            <DialogTitle>{dialog?.mode === 'rename' ? 'Rename view' : 'Save view'}</DialogTitle>
                            <DialogDescription>
                                {dialog?.mode === 'rename'
                                    ? 'Only the name changes; the filters stay as saved.'
                                    : `Saves this ${LIST_LABELS[resource].toLowerCase()} list's filters, search and sort. Only you can see your views.`}
                            </DialogDescription>
                        </DialogHeader>
                        <div className="space-y-4 py-4">
                            <div className="space-y-2">
                                <Label htmlFor="saved-view-name">Name *</Label>
                                <Input id="saved-view-name" value={name} maxLength={NAME_MAX} autoFocus required
                                    onChange={(e) => setName(e.target.value)} placeholder="e.g. Open criticals for Acme" />
                            </div>
                            {dialog?.mode === 'create' && (
                                <label className="flex items-center gap-2 text-sm text-muted-foreground">
                                    <Checkbox checked={pinned} onCheckedChange={(c) => setPinned(c === true)} />
                                    Pin it above the filters
                                </label>
                            )}
                        </div>
                        <DialogFooter>
                            <Button type="button" variant="outline" onClick={() => setDialog(null)}>Cancel</Button>
                            <Button type="submit" disabled={!name.trim() || busy}>
                                {dialog?.mode === 'rename' ? 'Rename' : 'Save view'}
                            </Button>
                        </DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>
            <ConfirmDialog />
        </div>
    );
}
