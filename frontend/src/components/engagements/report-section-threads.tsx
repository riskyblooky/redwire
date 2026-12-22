'use client';

import { useEffect, useRef, useState } from 'react';
import { ChevronRight, MessageSquare } from 'lucide-react';
import type { Thread } from '@/lib/hooks/use-discussions';
import type { AssignedUser } from '@/lib/hooks/use-engagements';
import { cn } from '@/lib/utils';
import ThreadCard from '@/components/discussions/thread-card';
import NewThreadDialog from '@/components/discussions/new-thread-dialog';

interface ReportSectionThreadsProps {
    engagementId: string;
    sectionId: string;
    /** This section's threads (the tab fetches all report-section threads once). */
    threads: Thread[];
    currentUserId?: string;
    users?: AssignedUser[];
    /** Open on mount and scroll into view (deep link to this section). */
    focus?: boolean;
    targetCommentId?: string | null;
    targetThreadId?: string | null;
}

/**
 * Collapsible review-thread list under a report builder section. Collapsed by
 * default; highlight (anchored) comments also show in the editor's rail.
 */
export function ReportSectionThreads({
    engagementId, sectionId, threads, currentUserId, users, focus, targetCommentId, targetThreadId,
}: ReportSectionThreadsProps) {
    const [open, setOpen] = useState(false);
    const rootRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        if (!focus) return;
        setOpen(true);
        const t = setTimeout(() => rootRef.current?.scrollIntoView({ block: 'center', behavior: 'smooth' }), 300);
        return () => clearTimeout(t);
    }, [focus]);

    const openCount = threads.filter((t) => !t.is_resolved).length;

    return (
        <div ref={rootRef} className={cn('rounded-md border', open ? 'border-slate-800 bg-slate-900/40' : 'border-slate-800/60')}>
            <div className="flex items-center gap-2 px-2 py-0.5">
                <button
                    type="button"
                    onClick={() => setOpen((v) => !v)}
                    className="flex flex-1 items-center gap-2 text-left"
                    aria-expanded={open}
                >
                    <ChevronRight className={cn('h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform', open && 'rotate-90')} />
                    <MessageSquare className="h-3.5 w-3.5 shrink-0 text-primary" />
                    <span className="text-xs font-medium text-slate-300">Review threads</span>
                    <span className="text-xs text-slate-500">
                        {threads.length === 0 ? 'none yet' : `${threads.length} · ${openCount} open`}
                    </span>
                </button>
                <NewThreadDialog engagementId={engagementId} resourceType="report_section" resourceId={sectionId} compact />
            </div>
            {open && (
                <div className="space-y-3 border-t border-slate-800/60 p-3">
                    {threads.length === 0 ? (
                        <p className="py-4 text-center text-xs text-slate-500">
                            No threads yet. Start one, or select text in the editor to comment on it.
                        </p>
                    ) : (
                        threads.map((thread) => (
                            <ThreadCard
                                key={thread.id}
                                thread={thread}
                                currentUserId={currentUserId}
                                users={users}
                                targetCommentId={targetCommentId}
                                targetThreadId={targetThreadId}
                            />
                        ))
                    )}
                </div>
            )}
        </div>
    );
}
