'use client';

import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Clock, History, RotateCcw, User as UserIcon } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { MarkdownPreview } from '@/components/ui/markdown-editor';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { useNoteVersion, useNoteVersions, useRestoreNoteVersion, type NoteVersionSummary } from '@/lib/hooks/use-notes';
import { cn, parseUTCDate, pluralize, timeAgo } from '@/lib/utils';
import { formatDateTime } from '@/lib/dates';
import { QueryError } from '@/components/ui/query-error';

function formatSize(chars: number): string {
    if (chars < 1000) return `${chars} ${pluralize(chars, 'char')}`;
    return `${(chars / 1000).toFixed(1)}k chars`;
}

function authorName(v: NoteVersionSummary): string {
    return v.changed_by_full_name || v.changed_by_username || 'Unknown';
}

interface NoteVersionHistoryDialogProps {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    noteId: string;
    engagementId: string;
    /** The same right as the note's edit controls (useCanEdit). */
    canRestore: boolean;
    /** Close this tab's live editor before the restore. Its Y.js document
     *  holds the current text and would save it back over the restore. */
    onBeforeRestore: () => Promise<void>;
    /** Reopen the editor. `restoredTitle` is set when the restore succeeded. */
    onAfterRestore: (restoredTitle: string | null) => void;
}

/** A note's saved versions: pick one to preview it read-only, and restore it
 *  (with confirmation) if you may edit the note. */
export function NoteVersionHistoryDialog({
    open, onOpenChange, noteId, engagementId, canRestore, onBeforeRestore, onAfterRestore,
}: NoteVersionHistoryDialogProps) {
    const [selectedId, setSelectedId] = useState<string | null>(null);
    const { data: versions = [], isLoading, isError, error, refetch } = useNoteVersions(noteId, open);
    const { data: selected, isLoading: selectedLoading, isError: selectedFailed, error: selectedError, refetch: refetchSelected } = useNoteVersion(noteId, open ? selectedId : null);
    const restore = useRestoreNoteVersion();
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // Select the newest version when the list arrives; reset on a note switch.
    useEffect(() => { setSelectedId(null); }, [noteId]);
    useEffect(() => {
        if (open && !selectedId && versions.length > 0) setSelectedId(versions[0].id);
    }, [open, selectedId, versions]);

    const handleRestore = async () => {
        if (!selected) return;
        const ok = await confirm({
            title: `Restore version ${selected.version}?`,
            description: "The note's title and content will be replaced with this version. "
                + 'The current state is saved as a new version first, so you can undo this by restoring again.',
            confirmLabel: 'Restore',
            variant: 'warning',
        });
        if (ok !== true) return;
        await onBeforeRestore();
        try {
            await restore.mutateAsync({ noteId, versionId: selected.id, engagementId });
            toast.success(`Restored version ${selected.version}`);
            onAfterRestore(selected.title);
            onOpenChange(false);
        } catch (e) {
            onAfterRestore(null);
            toast.error(getErrorMessage(e, 'Failed to restore version'));
        }
    };

    return (
        <>
            <Dialog open={open} onOpenChange={onOpenChange}>
                <DialogContent className="max-w-5xl h-[80vh] flex flex-col gap-0 p-0 bg-card border-border overflow-hidden">
                    <DialogHeader className="px-6 pt-5 pb-4 border-b border-border">
                        <DialogTitle className="flex items-center gap-2 text-foreground">
                            <History className="h-5 w-5 text-primary" />
                            Version history
                        </DialogTitle>
                        <DialogDescription className="text-muted-foreground">
                            A version is saved before each edit (once per live editing session).
                        </DialogDescription>
                    </DialogHeader>

                    <div className="flex flex-1 min-h-0 flex-col sm:flex-row">
                        {/* Version list */}
                        <div className="sm:w-64 shrink-0 border-b sm:border-b-0 sm:border-r border-border overflow-y-auto max-h-48 sm:max-h-none">
                            {isError ? (
                                <QueryError compact title="Couldn't load the versions" error={error} onRetry={() => { void refetch(); }} />
                            ) : isLoading ? (
                                <div className="flex justify-center py-10"><Spinner /></div>
                            ) : versions.length === 0 ? (
                                <p className="px-4 py-10 text-center text-sm text-muted-foreground">
                                    No saved versions yet.
                                </p>
                            ) : versions.map((v) => (
                                <button
                                    key={v.id}
                                    type="button"
                                    onClick={() => setSelectedId(v.id)}
                                    aria-current={v.id === selectedId}
                                    className={cn(
                                        'w-full text-left px-4 py-2.5 border-b border-border/50 transition-colors',
                                        v.id === selectedId ? 'bg-primary/10' : 'hover:bg-accent',
                                    )}
                                >
                                    <div className="flex items-center justify-between gap-2">
                                        <span className={cn('font-mono text-xs font-bold',
                                            v.id === selectedId ? 'text-primary' : 'text-foreground')}>
                                            v{v.version}
                                        </span>
                                        <span className="text-[10px] text-muted-foreground flex items-center gap-1">
                                            <Clock className="h-2.5 w-2.5" />
                                            {timeAgo(v.created_at)}
                                        </span>
                                    </div>
                                    <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
                                        <span className="flex items-center gap-1 truncate">
                                            <UserIcon className="h-2.5 w-2.5 shrink-0" />
                                            <span className="truncate">{authorName(v)}</span>
                                        </span>
                                        <span className="shrink-0">{formatSize(v.size)}</span>
                                    </div>
                                </button>
                            ))}
                        </div>

                        {/* Read-only preview */}
                        <div className="flex-1 min-w-0 flex flex-col min-h-0">
                            {selectedFailed ? (
                                <QueryError title="Couldn't load this version" error={selectedError} onRetry={() => { void refetchSelected(); }} />
                            ) : selectedLoading ? (
                                <div className="flex flex-1 items-center justify-center"><Spinner size="lg" className="text-primary" /></div>
                            ) : selected ? (
                                <>
                                    <div className="px-6 py-3 border-b border-border">
                                        <h3 className="text-base font-semibold text-foreground truncate">
                                            {selected.title || 'Untitled'}
                                        </h3>
                                        <p className="mt-1 text-xs text-muted-foreground">
                                            Saved {formatDateTime(parseUTCDate(selected.created_at))}, before an edit by {authorName(selected)}
                                        </p>
                                    </div>
                                    <div className="flex-1 overflow-y-auto px-6 py-4">
                                        {selected.content
                                            ? <MarkdownPreview value={selected.content} />
                                            : <p className="text-sm italic text-muted-foreground">This version has no content.</p>}
                                    </div>
                                    {canRestore && (
                                        <div className="px-6 py-3 border-t border-border flex items-center justify-between gap-3">
                                            <span className="text-[11px] text-muted-foreground">
                                                Restoring saves the current state as a new version first.
                                            </span>
                                            <Button size="sm" onClick={handleRestore} disabled={restore.isPending} className="gap-1.5 shrink-0">
                                                {restore.isPending ? <Spinner size="sm" /> : <RotateCcw className="h-3.5 w-3.5" />}
                                                Restore this version
                                            </Button>
                                        </div>
                                    )}
                                </>
                            ) : (
                                <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">
                                    Select a version to preview it.
                                </div>
                            )}
                        </div>
                    </div>
                </DialogContent>
            </Dialog>
            <ConfirmDialog />
        </>
    );
}
