'use client';

import { useState, useEffect, useRef } from 'react';
import { Thread } from '@/lib/hooks/use-discussions';
import { useComments, useUpdateThread, useDeleteThread } from '@/lib/hooks/use-discussions';
import { useCanDelete, usePermission } from '@/lib/hooks/use-permissions';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { ChevronDown, ChevronUp, CheckCircle2, MessageSquare, Trash2, Quote as QuoteIcon } from 'lucide-react';
import CommentItem from './comment-item';
import NewCommentForm from './new-comment-form';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { toast } from 'sonner';
import { fieldLabel } from './field-labels';
import { Spinner } from '@/components/ui/spinner';
import type { User } from '@/lib/types';
import { QueryError } from '@/components/ui/query-error';

interface ThreadCardProps {
    thread: Thread;
    currentUserId?: string;
    users?: Partial<User>[];
    /** Deep-link target comment id (?commentId=). If it lives in this thread,
     *  auto-expand and let CommentItem scroll/flash it. */
    targetCommentId?: string | null;
    /** Deep-link target thread id (?threadId=). If this IS that thread,
     *  auto-expand, scroll into view, and flash it. */
    targetThreadId?: string | null;
}

export default function ThreadCard({ thread, currentUserId, users, targetCommentId, targetThreadId }: ThreadCardProps) {
    const [isExpanded, setIsExpanded] = useState(false);
    const { data: comments = [], isLoading, isError, error, refetch } = useComments(thread.id);

    const rootRef = useRef<HTMLDivElement>(null);
    const [flash, setFlash] = useState(false);

    // Auto-expand once when the deep-linked comment is in this thread.
    const containsTarget = !!targetCommentId && comments.some((c) => c.id === targetCommentId);
    const isTargetThread = !!targetThreadId && thread.id === targetThreadId;
    useEffect(() => {
        if (containsTarget || isTargetThread) setIsExpanded(true);
    }, [containsTarget, isTargetThread]);

    // Scroll to and flash the card when it's the deep-linked thread.
    useEffect(() => {
        if (!isTargetThread) return;
        const t = setTimeout(() => {
            rootRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
            setFlash(true);
        }, 150);
        const off = setTimeout(() => setFlash(false), 3200);
        return () => { clearTimeout(t); clearTimeout(off); };
    }, [isTargetThread]);
    const updateThread = useUpdateThread();
    const deleteThread = useDeleteThread();
    const canDelete = useCanDelete(thread.engagement_id, 'discussion', thread.created_by);
    // Same rule as PUT /threads: discussion_edit, creator included
    // (usePermission passes admins and team leads).
    const canResolve = usePermission(thread.engagement_id, 'discussion_edit');
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const handleToggleResolved = async () => {
        try {
            await updateThread.mutateAsync({
                id: thread.id,
                is_resolved: !thread.is_resolved,
            });
        } catch (error) {
            toast.error(getErrorMessage(error, 'Failed to update thread'));
        }
    };

    const handleDelete = async () => {
        const confirmed = await confirm({
            title: 'Delete Thread',
            description: `Delete thread "${thread.title}" and all its comments?`,
        });
        if (!confirmed) return;
        try {
            await deleteThread.mutateAsync(thread.id);
            toast.success('Thread deleted');
        } catch (error) {
            toast.error(getErrorMessage(error, 'Failed to delete thread'));
        }
    };


    return (
        <>
            <div ref={rootRef} className={`rounded-lg overflow-hidden scroll-mt-24 transition-colors ${flash ? 'border-2 border-indigo-500/60 bg-indigo-500/10' : 'border border-slate-800 bg-slate-900/30'}`}>
                {/* Thread Header */}
                <div
                    className="p-4 cursor-pointer hover:bg-slate-800/30 transition-colors"
                    onClick={() => setIsExpanded(!isExpanded)}
                >
                    <div className="flex items-start justify-between gap-3">
                        <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2 mb-1">
                                <h4 className="text-base font-medium text-white truncate">
                                    {thread.title}
                                </h4>
                                {thread.is_resolved ? (
                                    <Badge className="bg-green-500/10 text-green-400 border-green-500/20 text-xs">
                                        <CheckCircle2 className="h-3 w-3 mr-1" />
                                        Resolved
                                    </Badge>
                                ) : (
                                    <Badge variant="outline" className="text-slate-400 border-slate-700 text-xs">
                                        Open
                                    </Badge>
                                )}
                            </div>
                            {/* Anchored (peer-review) threads: show the field +
                                highlighted text so the "<Field> #N" title keeps its
                                context. */}
                            {thread.anchor?.quote && (
                                <div className="flex items-start gap-1.5 mb-1 text-xs">
                                    <QuoteIcon className="h-3 w-3 shrink-0 mt-0.5 text-amber-500/70" />
                                    <span className="min-w-0">
                                        <span className="text-slate-500">{fieldLabel(thread.resource_type, thread.anchor.field)}: </span>
                                        <span className="italic text-amber-300/90 line-clamp-2">“{thread.anchor.quote}”</span>
                                    </span>
                                </div>
                            )}
                            <div className="flex items-center gap-3 text-xs text-slate-500">
                                <span className="flex items-center gap-1">
                                    <MessageSquare className="h-3 w-3" />
                                    {thread.comment_count || 0} {thread.comment_count === 1 ? 'comment' : 'comments'}
                                </span>
                            </div>
                        </div>

                        <div className="flex items-center gap-2">
                            {canResolve && (
                                <Button
                                    variant="ghost"
                                    size="sm"
                                    onClick={(e) => {
                                        e.stopPropagation();
                                        handleToggleResolved();
                                    }}
                                    disabled={updateThread.isPending}
                                    className={`text-xs h-7 ${thread.is_resolved
                                        ? 'text-slate-400 hover:text-white'
                                        : 'text-green-400 hover:text-green-300'
                                        }`}
                                >
                                    {thread.is_resolved ? 'Reopen' : 'Resolve'}
                                </Button>
                            )}
                            {canDelete && (
                                <Button aria-label="Delete thread"
                                    variant="ghost"
                                    size="sm"
                                    onClick={(e) => {
                                        e.stopPropagation();
                                        handleDelete();
                                    }}
                                    disabled={deleteThread.isPending}
                                    className="h-7 w-7 p-0 text-red-400 hover:text-red-300 hover:bg-red-500/10"
                                >
                                    <Trash2 className="h-4 w-4" />
                                </Button>
                            )}
                            <Button aria-label={isExpanded ? 'Collapse' : 'Expand'}
                                aria-expanded={isExpanded}
                                variant="ghost"
                                size="icon"
                                className="h-6 w-6 text-slate-400"
                            >
                                {isExpanded ? (
                                    <ChevronUp className="h-4 w-4" />
                                ) : (
                                    <ChevronDown className="h-4 w-4" />
                                )}
                            </Button>
                        </div>
                    </div>
                </div>

                {/* Thread Content (Comments) */}
                {isExpanded && (
                    <div className="border-t border-slate-800">
                        <div className="p-4 space-y-3 bg-slate-950/30">
                            {isError ? (
                                <QueryError compact title="Couldn't load the replies" error={error} onRetry={() => { void refetch(); }} />
                            ) : isLoading ? (
                                <div className="flex items-center justify-center py-8">
                                    <Spinner size="lg" className="text-primary" />
                                </div>
                            ) : comments.length > 0 ? (
                                <div className="space-y-2">
                                    {comments.map((comment) => (
                                        <CommentItem
                                            key={comment.id}
                                            comment={comment}
                                            engagementId={thread.engagement_id}
                                            currentUserId={currentUserId}
                                            users={users}
                                            highlight={comment.id === targetCommentId}
                                        />
                                    ))}
                                </div>
                            ) : (
                                <div className="text-center py-6 text-sm text-slate-500">
                                    No comments yet. Be the first to comment!
                                </div>
                            )}

                            {/* New Comment Form */}
                            <div className="pt-3 border-t border-slate-800/50">
                                <NewCommentForm threadId={thread.id} engagementId={thread.engagement_id} />
                            </div>
                        </div>
                    </div>
                )}
            </div>
            <ConfirmDialog />
        </>
    );
}
