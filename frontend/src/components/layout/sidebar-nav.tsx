'use client';

/**
 * The sidebar's navigation: Pinned (the user's own, server-side), the app's
 * pages in labelled sections, Plugins, and Recent (records opened in this
 * browser). Collapsed, section labels and Recent hide and every item gets a
 * tooltip. Which pages show is decided by the caller (permission gating stays
 * in DashboardLayout); a pinned page the user can no longer see is skipped.
 *
 * Each section folds on its header (saved per user, ui_preferences
 * collapsed_sections); the folding is ignored while the sidebar itself is
 * collapsed to icons. Pins reorder by drag, from each pin's menu (Move up /
 * down) or with Alt+Up / Alt+Down on a focused pin. Section titles live in
 * lib/sidebar.ts SIDEBAR_SECTIONS.
 */
import { Suspense, useEffect, useMemo, useRef, useState, type DragEvent, type KeyboardEvent, type ReactNode } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import {
    ArrowDown, ArrowUp, BookOpen, Briefcase, Bug, CheckSquare, ChevronDown, GripVertical, Lock, Paperclip,
    Pin, PinOff, Server, Sparkles, StickyNote, X, type LucideIcon,
} from 'lucide-react';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import {
    DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuShortcut, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import { useCollapsedSections, usePins } from '@/lib/hooks/use-ui-preferences';
import { useChangelogDot } from '@/lib/hooks/use-changelog';
import {
    RECENTS_EVENT, SECTION_TITLES, clipEngagementName, forgetRecent, groupNav, isPinActive, isSectionId, readRecents,
    visibleRecents, type PinnedItem, type RecentItem, type RecordKind, type SidebarSectionId,
} from '@/lib/sidebar';

export interface SidebarNavItem {
    title: string;
    href: string;
    icon: LucideIcon;
    section: string;
    badge?: string;
}

const RECORD_ICONS: Record<RecordKind, LucideIcon> = {
    engagement: Briefcase,
    finding: Bug,
    testcase: CheckSquare,
    note: StickyNote,
    vault_item: Lock,
    asset: Server,
    evidence: Paperclip,
};

const RECORD_NOUN: Record<RecordKind, string> = {
    engagement: 'Engagement',
    finding: 'Finding',
    testcase: 'Test case',
    note: 'Note',
    vault_item: 'Vault item',
    asset: 'Asset',
    evidence: 'Evidence',
};

function isActivePath(pathname: string | null, href: string): boolean {
    return !!pathname && (pathname === href || pathname.startsWith(href + '/'));
}

/** A section's header. Expanded: a toggle that folds the section (when it has
 *  an id users can save); collapsed to icons: a divider, folding ignored. */
function SectionHeader({ id, title, expanded, folded, onToggle }: {
    id: string; title: ReactNode; expanded: boolean; folded?: boolean; onToggle?: () => void;
}) {
    if (!expanded) return <div className="mx-2 mb-1 border-t border-slate-800/60" aria-hidden />;
    // Console-style title: an accent tick, the title in tracked mono caps, and
    // a hairline in the accent running to the edge (all accent / palette tokens).
    const inner = (
        <>
            <span className={cn('h-2.5 w-0.5 shrink-0 rounded-full bg-primary', folded && 'opacity-50')} aria-hidden />
            <span className={cn(
                'truncate font-mono text-[10px] font-semibold uppercase tracking-[0.2em] transition-colors',
                folded ? 'text-slate-500' : 'text-primary/90',
            )}>
                {title}
            </span>
            <span className="h-px min-w-3 flex-1 bg-gradient-to-r from-primary/35 to-transparent" aria-hidden />
        </>
    );
    if (!onToggle) return <div className="flex items-center gap-2 px-3 pb-1">{inner}</div>;
    return (
        <button
            type="button"
            onClick={onToggle}
            aria-expanded={!folded}
            aria-controls={`sidebar-section-${id}`}
            className={cn(
                'group/sec flex w-full items-center gap-2 rounded px-3 pb-1 text-left',
                'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring',
            )}
        >
            {inner}
            <ChevronDown
                className={cn('h-3 w-3 shrink-0 text-slate-500 opacity-0 transition-all group-hover/sec:text-primary group-hover/sec:opacity-100 group-focus-visible/sec:opacity-100',
                    folded && '-rotate-90 opacity-100')}
                aria-hidden
            />
        </button>
    );
}

interface ItemProps {
    href: string;
    icon: LucideIcon;
    label: string;
    hint?: string;
    active: boolean;
    expanded: boolean;
    activeClass?: string;
    badge?: string;
    /** Hover action (pin / unpin / forget), shown when expanded. */
    action?: { icon: LucideIcon; label: string; onClick: () => void };
    /** Extra hover control placed before ``action`` (a pinned row's menu). */
    menu?: ReactNode;
    small?: boolean;
    /** Unseen marker: a dot after the label (on the icon when collapsed). */
    dot?: string;
    /** A muted second line under the label (a pinned record's engagement). */
    sub?: string;
    /** Show the tooltip while expanded too (the label or ``sub`` may be truncated). */
    alwaysTooltip?: boolean;
    /** Props for the row wrapper (drag and drop). */
    rowProps?: React.HTMLAttributes<HTMLDivElement> & { draggable?: boolean; 'data-pin-key'?: string };
    onLinkKeyDown?: (e: KeyboardEvent<HTMLAnchorElement>) => void;
}

function NavRow({
    href, icon: Icon, label, hint, active, expanded, activeClass, badge, action, menu, small, dot, sub, alwaysTooltip,
    rowProps, onLinkKeyDown,
}: ItemProps) {
    const actionCount = expanded ? (action ? 1 : 0) + (menu ? 1 : 0) : 0;
    const link = (
        <Link
            href={href}
            aria-label={dot ? `${label} (${dot})` : expanded ? (sub ? `${label}, ${sub}` : undefined) : label}
            onKeyDown={onLinkKeyDown}
            className={cn(
                'relative flex items-center gap-3 rounded-lg px-3 font-medium transition-colors',
                small || sub ? 'py-1.5 text-xs' : 'py-2 text-sm',
                sub && 'text-sm',
                active
                    ? cn(activeClass ?? 'bg-primary hover:bg-primary/90 text-white', 'shadow-lg')
                    : 'text-slate-400 hover:bg-slate-800 hover:text-white',
                actionCount === 1 && 'pr-9',
                actionCount === 2 && 'pr-14',
            )}
        >
            <Icon className={cn('shrink-0', small ? 'h-4 w-4' : 'h-5 w-5')} />
            {expanded && (
                <>
                    {sub ? (
                        <span className="flex min-w-0 flex-1 flex-col leading-tight">
                            <span className="truncate">{label}</span>
                            <span className={cn('truncate text-[11px] font-normal', active ? 'text-white/70' : 'text-slate-500')}>{sub}</span>
                        </span>
                    ) : (
                        <span className="flex-1 truncate">{label}</span>
                    )}
                    {badge && <Badge variant="secondary" className="ml-auto">{badge}</Badge>}
                    {dot && <span className="h-2 w-2 shrink-0 rounded-full bg-primary" aria-hidden />}
                </>
            )}
            {!expanded && dot && (
                <span className="absolute left-7 top-1 h-2 w-2 rounded-full bg-primary ring-2 ring-slate-900" aria-hidden />
            )}
        </Link>
    );
    const withTip = !expanded || alwaysTooltip;
    const extra = hint || dot || sub;
    const tip = (
        <TooltipContent side="right" sideOffset={8} className="max-w-xs">
            <div className="break-words">{label}</div>
            {extra && (
                <div className="mt-0.5 break-words text-xs text-slate-400">
                    {[hint ?? (sub ? undefined : dot), sub].filter(Boolean).join(' · ')}
                </div>
            )}
        </TooltipContent>
    );
    return (
        <div {...rowProps} className={cn('group relative', rowProps?.className)}>
            {withTip ? (
                <Tooltip delayDuration={expanded ? 500 : undefined}>
                    <TooltipTrigger asChild>{link}</TooltipTrigger>
                    {tip}
                </Tooltip>
            ) : link}
            {actionCount > 0 && (
                <div
                    className={cn(
                        'absolute right-1.5 top-1/2 flex -translate-y-1/2 gap-0.5 opacity-0 transition-opacity',
                        'focus-within:opacity-100 group-hover:opacity-100 has-[[data-state=open]]:opacity-100',
                    )}
                >
                    {menu}
                    {action && (
                        <button
                            type="button"
                            onClick={action.onClick}
                            aria-label={action.label}
                            title={action.label}
                            className={cn(
                                'rounded p-1',
                                active ? 'text-white/80 hover:bg-white/10 hover:text-white' : 'text-slate-500 hover:bg-slate-700 hover:text-white',
                            )}
                        >
                            <action.icon className="h-3.5 w-3.5" />
                        </button>
                    )}
                </div>
            )}
        </div>
    );
}

/** Recently opened records in this browser, live across tabs and pages. */
function useRecents(userId: string | undefined): RecentItem[] {
    const [recents, setRecents] = useState<RecentItem[]>([]);
    useEffect(() => {
        const load = () => setRecents(readRecents(userId));
        load();
        const onStorage = (e: StorageEvent) => { if (!e.key || e.key.startsWith('redwire_recent_items')) load(); };
        window.addEventListener(RECENTS_EVENT, load);
        window.addEventListener('storage', onStorage);
        return () => {
            window.removeEventListener(RECENTS_EVENT, load);
            window.removeEventListener('storage', onStorage);
        };
    }, [userId]);
    return recents;
}

/** The query string, for pins that link into an engagement tab (a note, a
 *  vault item). In its own Suspense boundary: useSearchParams would otherwise
 *  opt every page that renders the sidebar out of static rendering. */
function WithSearch({ children }: { children: (search: URLSearchParams | null) => ReactNode }) {
    const sp = useSearchParams();
    return <>{children(sp as unknown as URLSearchParams | null)}</>;
}

const DRAG_TYPE = 'application/x-redwire-pin';

interface PinnedListProps {
    shownPins: PinnedItem[];
    allPins: PinnedItem[];
    pages: Map<string, { icon: LucideIcon; title: string; plugin?: boolean }>;
    pathname: string | null;
    search: URLSearchParams | null;
    expanded: boolean;
    toggle: (p: PinnedItem) => void;
    move: (from: number, to: number) => void;
}

function PinnedList({ shownPins, allPins, pages, pathname, search, expanded, toggle, move }: PinnedListProps) {
    const dragFrom = useRef<number | null>(null);
    const [drop, setDrop] = useState<{ index: number; after: boolean } | null>(null);
    const refocus = useRef<string | null>(null);

    // A pin moved from the keyboard: React re-inserts its row, which drops
    // focus, so put it back on the moved link.
    useEffect(() => {
        if (!refocus.current) return;
        const el = document.querySelector<HTMLElement>(`[data-pin-key="${CSS.escape(refocus.current)}"] a`);
        refocus.current = null;
        el?.focus();
    }, [allPins]);

    const realIndex = (p: PinnedItem) => allPins.indexOf(p);
    // Up / down step over pins this user can't see (hidden nav pages).
    const moveBy = (i: number, delta: -1 | 1, keepFocus = false) => {
        const target = shownPins[i + delta];
        if (!target) return;
        if (keepFocus) refocus.current = `${shownPins[i].kind}:${shownPins[i].key}`;
        move(realIndex(shownPins[i]), realIndex(target));
    };

    const onDragStart = (i: number) => (e: DragEvent<HTMLDivElement>) => {
        dragFrom.current = realIndex(shownPins[i]);
        e.dataTransfer.effectAllowed = 'move';
        e.dataTransfer.setData(DRAG_TYPE, String(dragFrom.current));
    };
    const onDragOver = (i: number) => (e: DragEvent<HTMLDivElement>) => {
        if (dragFrom.current === null) return;  // not one of ours (a file, a link from elsewhere)
        e.preventDefault();
        e.dataTransfer.dropEffect = 'move';
        const r = e.currentTarget.getBoundingClientRect();
        const after = e.clientY > r.top + r.height / 2;
        if (drop?.index !== i || drop.after !== after) setDrop({ index: i, after });
    };
    const onDrop = (i: number) => (e: DragEvent<HTMLDivElement>) => {
        const from = dragFrom.current;
        if (from === null || !drop) return;
        e.preventDefault();
        let to = realIndex(shownPins[i]) + (drop.after ? 1 : 0);
        if (from < to) to -= 1;
        move(from, to);
        dragFrom.current = null;
        setDrop(null);
    };
    const onDragEnd = () => { dragFrom.current = null; setDrop(null); };

    return (
        <>
            {shownPins.map((p, i) => {
                const page = p.kind === 'nav' ? pages.get(p.href) : undefined;
                const icon = page?.icon ?? (p.kind === 'nav' ? Pin : RECORD_ICONS[p.kind]);
                const label = page?.title ?? p.label;
                const pinKey = `${p.kind}:${p.key}`;
                const sub = p.kind === 'nav' ? undefined : clipEngagementName(p.kind, p.engagement_name);
                const showDrop = drop?.index === i;
                return (
                    <NavRow
                        key={pinKey}
                        href={p.href}
                        icon={icon}
                        label={label}
                        hint={p.kind === 'nav' ? undefined : RECORD_NOUN[p.kind]}
                        sub={expanded ? sub : undefined}
                        alwaysTooltip={p.kind !== 'nav'}
                        active={isPinActive(p, pathname, search)}
                        activeClass={page?.plugin ? 'bg-emerald-600 hover:bg-emerald-700 text-white' : undefined}
                        expanded={expanded}
                        action={{ icon: PinOff, label: `Unpin ${label}`, onClick: () => toggle(p) }}
                        onLinkKeyDown={expanded ? (e) => {
                            if (!e.altKey || (e.key !== 'ArrowUp' && e.key !== 'ArrowDown')) return;
                            e.preventDefault();
                            moveBy(i, e.key === 'ArrowUp' ? -1 : 1, true);
                        } : undefined}
                        rowProps={expanded ? {
                            'data-pin-key': pinKey,
                            draggable: true,
                            onDragStart: onDragStart(i),
                            onDragOver: onDragOver(i),
                            onDrop: onDrop(i),
                            onDragEnd,
                            className: cn(
                                showDrop && !drop.after && 'before:absolute before:inset-x-2 before:-top-0.5 before:h-0.5 before:rounded before:bg-primary',
                                showDrop && drop.after && 'after:absolute after:inset-x-2 after:-bottom-0.5 after:h-0.5 after:rounded after:bg-primary',
                            ),
                        } : undefined}
                        menu={expanded && shownPins.length > 1 ? (
                            <DropdownMenu>
                                <DropdownMenuTrigger asChild>
                                    <button
                                        type="button"
                                        aria-label={`Move ${label}`}
                                        title="Drag to reorder, or open to move"
                                        className="cursor-grab rounded p-1 text-slate-500 hover:bg-slate-700 hover:text-white data-[state=open]:bg-slate-700 data-[state=open]:text-white"
                                    >
                                        <GripVertical className="h-3.5 w-3.5" />
                                    </button>
                                </DropdownMenuTrigger>
                                <DropdownMenuContent side="right" align="start" className="w-48">
                                    <DropdownMenuItem disabled={i === 0} onSelect={() => moveBy(i, -1)}>
                                        <ArrowUp className="mr-2 h-4 w-4" /> Move up
                                        <DropdownMenuShortcut>Alt+↑</DropdownMenuShortcut>
                                    </DropdownMenuItem>
                                    <DropdownMenuItem disabled={i === shownPins.length - 1} onSelect={() => moveBy(i, 1)}>
                                        <ArrowDown className="mr-2 h-4 w-4" /> Move down
                                        <DropdownMenuShortcut>Alt+↓</DropdownMenuShortcut>
                                    </DropdownMenuItem>
                                    <DropdownMenuSeparator />
                                    <DropdownMenuItem onSelect={() => toggle(p)}>
                                        <PinOff className="mr-2 h-4 w-4" /> Unpin
                                    </DropdownMenuItem>
                                </DropdownMenuContent>
                            </DropdownMenu>
                        ) : undefined}
                    />
                );
            })}
        </>
    );
}

interface SidebarNavProps {
    /** Pages this user may see, already permission-filtered. */
    items: SidebarNavItem[];
    sections: { id: string; label: string }[];
    pluginItems: { label: string; path: string; icon: LucideIcon }[];
    pathname: string | null;
    expanded: boolean;
    userId: string | undefined;
}

export function SidebarNav({ items, sections, pluginItems, pathname, expanded, userId }: SidebarNavProps) {
    const { pins, toggle, move } = usePins();
    const sectionState = useCollapsedSections();
    const recents = useRecents(userId);

    // Pinned pages resolve against what the user can see now, so a pin never
    // reveals a page their permissions hide.
    const pages = useMemo(() => {
        const m = new Map<string, { icon: LucideIcon; title: string; plugin?: boolean }>();
        for (const i of items) m.set(i.href, { icon: i.icon, title: i.title });
        for (const p of pluginItems) m.set(p.path, { icon: p.icon, title: p.label, plugin: true });
        return m;
    }, [items, pluginItems]);

    const shownPins = pins.filter(p => p.kind !== 'nav' || pages.has(p.href));
    const pinnedPages = new Set(shownPins.filter(p => p.kind === 'nav').map(p => p.href));
    const grouped = groupNav(items, sections, pinnedPages);
    const recent = visibleRecents(recents, pins);
    const shownPlugins = pluginItems.filter(p => !pinnedPages.has(p.path));

    const pinNav = (href: string, title: string): PinnedItem => ({ kind: 'nav', key: href, label: title, href });

    // Folding only applies to the full-width sidebar; collapsed, every icon shows.
    const folded = (id: string) => expanded && isSectionId(id) && sectionState.isCollapsed(id);
    const header = (id: string, title: string) => (
        <SectionHeader
            id={id}
            title={title}
            expanded={expanded}
            folded={folded(id)}
            onToggle={isSectionId(id) ? () => sectionState.toggle(id as SidebarSectionId) : undefined}
        />
    );

    const pinnedList = (search: URLSearchParams | null) => (
        <PinnedList
            shownPins={shownPins} allPins={pins} pages={pages} pathname={pathname} search={search}
            expanded={expanded} toggle={toggle} move={move}
        />
    );

    return (
        <TooltipProvider delayDuration={150}>
            <nav className="space-y-4" aria-label="Main">
                {shownPins.length > 0 && (
                    <div className="space-y-1">
                        {header('pinned', SECTION_TITLES.pinned)}
                        {!folded('pinned') && (
                            <div id="sidebar-section-pinned" className="space-y-1">
                                <Suspense fallback={pinnedList(null)}>
                                    <WithSearch>{pinnedList}</WithSearch>
                                </Suspense>
                            </div>
                        )}
                    </div>
                )}

                {grouped.map(section => (
                    <div key={section.id} className="space-y-1">
                        {header(section.id, section.label)}
                        {!folded(section.id) && (
                            <div id={`sidebar-section-${section.id}`} className="space-y-1">
                                {section.items.map(item => (
                                    <NavRow
                                        key={item.href}
                                        href={item.href}
                                        icon={item.icon}
                                        label={item.title}
                                        badge={item.badge}
                                        active={isActivePath(pathname, item.href)}
                                        expanded={expanded}
                                        action={{ icon: Pin, label: `Pin ${item.title}`, onClick: () => toggle(pinNav(item.href, item.title)) }}
                                    />
                                ))}
                            </div>
                        )}
                    </div>
                ))}

                {shownPlugins.length > 0 && (
                    <div className="space-y-1">
                        {header('plugins', SECTION_TITLES.plugins)}
                        {!folded('plugins') && (
                            <div id="sidebar-section-plugins" className="space-y-1">
                                {shownPlugins.map(item => (
                                    <NavRow
                                        key={item.path}
                                        href={item.path}
                                        icon={item.icon}
                                        label={item.label}
                                        active={isActivePath(pathname, item.path)}
                                        activeClass="bg-emerald-600 hover:bg-emerald-700 text-white"
                                        expanded={expanded}
                                        action={{ icon: Pin, label: `Pin ${item.label}`, onClick: () => toggle(pinNav(item.path, item.label)) }}
                                    />
                                ))}
                            </div>
                        )}
                    </div>
                )}

                {expanded && recent.length > 0 && (
                    <div className="space-y-0.5">
                        {header('recent', SECTION_TITLES.recent)}
                        {!folded('recent') && (
                            <div id="sidebar-section-recent" className="space-y-0.5">
                                {recent.map(r => {
                                    const sub = clipEngagementName(r.kind, r.engagement_name);
                                    return (
                                        <NavRow
                                            key={`${r.kind}:${r.key}`}
                                            href={r.href}
                                            icon={RECORD_ICONS[r.kind]}
                                            label={r.label}
                                            hint={RECORD_NOUN[r.kind]}
                                            sub={sub}
                                            alwaysTooltip
                                            active={pathname === r.href}
                                            activeClass="bg-slate-800 text-white"
                                            expanded={expanded}
                                            menu={
                                                <button
                                                    type="button"
                                                    aria-label={`Pin ${r.label}`}
                                                    title="Pin"
                                                    onClick={() => toggle({ kind: r.kind, key: r.key, label: r.label, href: r.href, ...(sub ? { engagement_name: sub } : {}) })}
                                                    className="rounded p-1 text-slate-500 hover:bg-slate-700 hover:text-white"
                                                >
                                                    <Pin className="h-3.5 w-3.5" />
                                                </button>
                                            }
                                            action={{ icon: X, label: `Remove ${r.label} from recent`, onClick: () => forgetRecent(userId, r.kind, r.key) }}
                                        />
                                    );
                                })}
                            </div>
                        )}
                    </div>
                )}
            </nav>
        </TooltipProvider>
    );
}

/** The sidebar footer: Help, and What's New with a dot while the running
 *  release's notes are unopened (cleared by visiting /changelog). */
export function SidebarFooterLinks({ pathname, expanded }: { pathname: string | null; expanded: boolean }) {
    const unseen = useChangelogDot();
    return (
        <TooltipProvider delayDuration={150}>
            <nav className="space-y-0.5" aria-label="Help and release notes">
                <NavRow href="/help" icon={BookOpen} label="Help" active={isActivePath(pathname, '/help')} expanded={expanded} small />
                <NavRow
                    href="/changelog"
                    icon={Sparkles}
                    label="What's New"
                    dot={unseen ? 'new release' : undefined}
                    active={isActivePath(pathname, '/changelog')}
                    expanded={expanded}
                    small
                />
            </nav>
        </TooltipProvider>
    );
}
