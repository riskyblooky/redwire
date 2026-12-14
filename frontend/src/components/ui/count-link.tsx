'use client';

/**
 * Click-through from a number to the list it counts (``listFilterHref``).
 *
 * A number links only when the list's filters reproduce it exactly. Two
 * things decide that besides the filters themselves:
 *
 * - **Scope.** The stats endpoints count every engagement for whoever sees
 *   every engagement (the bypass roles, or a group's view_all_engagements),
 *   else the caller's assigned engagements (or, in the "global" stats scope
 *   mode, every engagement, anonymised). The lists show the engagements
 *   where the caller holds the *_view permission. The two agree for someone
 *   who sees every engagement, and for one named engagement; otherwise they
 *   can differ, so an unscoped number only links for the former
 *   (``useCanLinkCounts``).
 * - **Excluded statuses.** Most finding totals leave out statuses with the
 *   'excluded' role (Withdrawn); the link then lists the counted statuses
 *   explicitly (``useCountedStatuses``).
 */

import Link from 'next/link';
import { useMemo, type ReactNode } from 'react';
import { useAuthStore } from '@/stores/auth-store';
import { useGlobalPermissions } from '@/lib/hooks/use-permissions';
import { useFindingStatusCatalog } from '@/lib/hooks/use-finding-statuses';
import { buildFindingStatuses } from '@/lib/finding-status';
import { cn } from '@/lib/utils';

/** Hover + keyboard focus affordance of a linked number. */
export const COUNT_LINK_CLASS =
    'rounded-sm underline-offset-4 decoration-dotted hover:underline hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring cursor-pointer';

/** ``children`` as a link to ``href``, or as plain text when ``href`` is null
 *  (the number can't be reproduced by a list filter). */
export function CountLink({ href, children, className, title, stopPropagation = false }: {
    href: string | null | undefined;
    children: ReactNode;
    className?: string;
    title?: string;
    /** Inside a clickable row: don't also trigger the row. */
    stopPropagation?: boolean;
}) {
    if (!href) return <span className={className}>{children}</span>;
    return (
        <Link
            href={href}
            title={title ?? 'Open the matching list'}
            className={cn(COUNT_LINK_CLASS, className)}
            onClick={stopPropagation ? (e) => e.stopPropagation() : undefined}
            onKeyDown={stopPropagation ? (e) => e.stopPropagation() : undefined}
        >
            {children}
        </Link>
    );
}

/** One chart slice / bar as a keyboard link (see ``ChartSliceLinks``). */
export interface SliceLink { key: string; label: string; count: unknown; href: string }

/** The keyboard path to a chart's slices: their links, visually hidden
 *  until one is focused. */
export function ChartSliceLinks({ items, label = 'Open the findings behind a slice' }: {
    items: SliceLink[];
    /** What the links open, for screen readers. */
    label?: string;
}) {
    if (items.length === 0) return null;
    return (
        <nav aria-label={label}
            className="sr-only focus-within:not-sr-only focus-within:flex flex-wrap gap-2 pt-1 text-[10px] text-muted-foreground">
            {items.map((i) => (
                <CountLink key={i.key} href={i.href}>{i.label}: {String(i.count)}</CountLink>
            ))}
        </nav>
    );
}

/** A Recharts slice's / bar's click, cursor and hover props, when it links. */
export function sliceProps(href: string | null | undefined, router: { push: (href: string) => void }) {
    return href
        ? { onClick: () => router.push(href), cursor: 'pointer', className: 'transition-opacity hover:opacity-75' }
        : {};
}

/** Whether the caller's list scope covers every engagement, as the stats
 *  scope does for them (see the module note). */
export function useSeesEveryEngagement(): boolean {
    const { user } = useAuthStore();
    const { data: perms } = useGlobalPermissions();
    return !!user?.sees_every_engagement || !!perms?.includes('view_all_engagements');
}

/** Whether a stats number in this scope can link to a list: always for one
 *  named engagement, else only for someone who sees every engagement. */
export function useCanLinkCounts(engagementId?: string | null): boolean {
    const seesAll = useSeesEveryEngagement();
    return !!engagementId || seesAll;
}

/** Finding status keys for the usual totals: ``counted`` (every status but
 *  the excluded ones) and ``open`` (counted and not resolved), matching the
 *  backend's status_roles sets. Null until the configured statuses have
 *  loaded (the built-in defaults could name the wrong set). */
export function useCountedStatuses(): { counted: string[]; open: string[] } | null {
    const { data } = useFindingStatusCatalog();
    return useMemo(() => {
        if (!data) return null;
        const statuses = buildFindingStatuses(data.statuses);
        const excluded = new Set(statuses.withRole('excluded'));
        const resolved = new Set(statuses.withRole('resolved'));
        const counted = statuses.list.map((s) => s.key).filter((k) => !excluded.has(k));
        return { counted, open: counted.filter((k) => !resolved.has(k)) };
    }, [data]);
}
