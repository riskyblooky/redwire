/**
 * my-queue-widget.tsx — "My queue": what is waiting on the current user
 * (GET /users/me/queue via useMyQueue):
 *
 *  - Reviews: findings in a review status (the `notify_reviewers` role) on
 *    engagements they're a member of with finding_view, not their own and
 *    not yet answered;
 *  - Mentions: unread mention notifications;
 *  - Ending soon: engagements they're assigned to that end within 7 days;
 *  - Template reviews: submissions in libraries they curate (only shown to
 *    curators).
 *
 * Each group shows its count and the first five items, each linking to its
 * target. Self-contained (own data, loading / error / empty states), so the
 * dashboard can drop it into any widget shell.
 */
'use client';

import type { ComponentType, ReactNode } from 'react';
import Link from 'next/link';
import { AtSign, CalendarClock, ClipboardCheck, FileCheck2, Inbox } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { EmptyState } from '@/components/ui/empty-state';
import { QueryError } from '@/components/ui/query-error';
import { Spinner } from '@/components/ui/spinner';
import { useMyQueue, type MyQueueGroup, type MyQueueItem } from '@/lib/hooks/use-my-queue';
import { useLiveInvalidate } from '@/lib/hooks/use-collaboration';
import { formatDate } from '@/lib/dates';
import { SEVERITY_BADGE } from '@/lib/severity';
import { cn, parseDateOnly, timeAgo } from '@/lib/utils';
import { TruncatedText } from '@/components/ui/record-label';

export interface MyQueueWidgetProps {
    /** Tighter spacing and no group descriptions, for a small dashboard tile. */
    compact?: boolean;
    className?: string;
}

const LIBRARY_LABEL: Record<string, string> = {
    finding: 'Finding template',
    testcase: 'Test case template',
    runbook: 'Runbook',
};

function daysUntil(wallClock: string): number {
    const end = parseDateOnly(wallClock);
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    end.setHours(0, 0, 0, 0);
    return Math.round((end.getTime() - today.getTime()) / 86_400_000);
}

function dueLabel(wallClock: string): string {
    const d = daysUntil(wallClock);
    if (d <= 0) return 'Ends today';
    if (d === 1) return 'Ends tomorrow';
    return `Ends in ${d} days · ${formatDate(parseDateOnly(wallClock))}`;
}

function ItemRow({ item, compact, meta }: { item: MyQueueItem; compact?: boolean; meta: ReactNode }) {
    const body = (
        <>
            <TruncatedText as="p" text={item.title} detail={item.subtitle ?? undefined} className="text-sm font-medium text-foreground group-hover:text-primary transition-colors" />
            <div className="flex items-center gap-1.5 mt-0.5 text-[11px] text-muted-foreground min-w-0">{meta}</div>
        </>
    );
    const cls = cn('group block rounded-md border border-transparent hover:border-border hover:bg-accent/40 transition-colors',
        compact ? 'px-2 py-1.5' : 'px-2.5 py-2');
    return (
        <li>
            {item.link ? <Link href={item.link} className={cls}>{body}</Link> : <div className={cls}>{body}</div>}
        </li>
    );
}

function Group({ icon: Icon, title, description, group, compact, meta }: {
    icon: ComponentType<{ className?: string }>;
    title: string;
    description: string;
    group: MyQueueGroup;
    compact?: boolean;
    meta: (item: MyQueueItem) => ReactNode;
}) {
    if (group.total === 0) return null;
    const more = group.total - group.items.length;
    return (
        <section aria-label={title}>
            <div className="flex items-center gap-2 mb-1">
                <Icon className="h-4 w-4 text-primary shrink-0" aria-hidden />
                <h4 className="text-xs font-bold uppercase tracking-wider text-muted-foreground">{title}</h4>
                <Badge variant="secondary" className="h-4 px-1.5 text-[10px] tabular-nums">{group.total}</Badge>
            </div>
            {!compact && <p className="text-[11px] text-muted-foreground/80 mb-1">{description}</p>}
            <ul className="space-y-0.5">
                {group.items.map(item => <ItemRow key={item.id} item={item} compact={compact} meta={meta(item)} />)}
            </ul>
            {more > 0 && <p className="text-[11px] text-muted-foreground px-2.5 mt-1">and {more} more</p>}
        </section>
    );
}

export function MyQueueWidget({ compact, className }: MyQueueWidgetProps) {
    const query = useMyQueue();
    useLiveInvalidate({ types: ['finding', 'engagement'], keys: [['my-queue']] });

    if (query.isLoading) {
        return (
            <div className={cn('flex flex-1 items-center justify-center py-8', className)}>
                <Spinner className="text-muted-foreground" />
            </div>
        );
    }
    if (query.isError || !query.data) {
        return <QueryError compact title="Couldn't load your queue" error={query.error}
            onRetry={() => { void query.refetch(); }} className={className} />;
    }

    const q = query.data;
    const templates = q.template_reviews;
    const total = q.reviews.total + q.mentions.total + q.ending_soon.total + (templates?.total ?? 0);
    if (total === 0) {
        return <EmptyState icon={Inbox} title="Nothing waiting on you"
            description={compact ? undefined : 'Reviews, mentions and engagements ending soon will show up here.'}
            className={cn(compact && 'py-6', className)} />;
    }

    return (
        <div className={cn('flex-1 overflow-y-auto custom-scrollbar pr-1', compact ? 'space-y-3' : 'space-y-5', className)}>
            <Group icon={ClipboardCheck} title="Reviews" compact={compact} group={q.reviews}
                description="Findings waiting for your peer review."
                meta={item => (
                    <>
                        {item.severity && (
                            <Badge variant="outline" className={cn('h-4 px-1.5 text-[9px] font-bold', SEVERITY_BADGE[item.severity] ?? SEVERITY_BADGE.INFO)}>
                                {item.severity}
                            </Badge>
                        )}
                        {item.status_label && <span className="shrink-0">{item.status_label}</span>}
                        {item.subtitle && <span className="truncate">· {item.subtitle}</span>}
                        {item.at && <span className="ml-auto shrink-0">{timeAgo(item.at)}</span>}
                    </>
                )} />
            <Group icon={AtSign} title="Mentions" compact={compact} group={q.mentions}
                description="Unread notes and threads that mention you."
                meta={item => (
                    <>
                        {item.subtitle && <span className="truncate">{item.subtitle}</span>}
                        {item.at && <span className="ml-auto shrink-0">{timeAgo(item.at)}</span>}
                    </>
                )} />
            <Group icon={CalendarClock} title="Ending soon" compact={compact} group={q.ending_soon}
                description="Your engagements ending within 7 days."
                meta={item => (
                    <>
                        {item.subtitle && <span className="truncate">{item.subtitle}</span>}
                        {item.due && <span className="ml-auto shrink-0">{dueLabel(item.due)}</span>}
                    </>
                )} />
            {templates && (
                <Group icon={FileCheck2} title="Template reviews" compact={compact} group={templates}
                    description="Submissions waiting in the libraries you curate."
                    meta={item => (
                        <>
                            {item.library && <span className="shrink-0">{LIBRARY_LABEL[item.library] ?? item.library}</span>}
                            {item.at && <span className="ml-auto shrink-0">{timeAgo(item.at)}</span>}
                        </>
                    )} />
            )}
        </div>
    );
}

export default MyQueueWidget;
