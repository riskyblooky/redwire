'use client';

/**
 * The sidebar's navigation: Pinned (the user's own, server-side), the app's
 * pages in labelled sections, Plugins, and Recent (records opened in this
 * browser). Collapsed, section labels and Recent hide and every item gets a
 * tooltip. Which pages show is decided by the caller (permission gating stays
 * in DashboardLayout); a pinned page the user can no longer see is skipped.
 */
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import Link from 'next/link';
import { BookOpen, Briefcase, Bug, CheckSquare, Pin, PinOff, Sparkles, X, type LucideIcon } from 'lucide-react';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import { usePins } from '@/lib/hooks/use-ui-preferences';
import { useChangelogDot } from '@/lib/hooks/use-changelog';
import {
    RECENTS_EVENT, forgetRecent, groupNav, readRecents, visibleRecents,
    type PinnedItem, type RecentItem, type RecordKind,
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
};

const RECORD_NOUN: Record<RecordKind, string> = {
    engagement: 'Engagement',
    finding: 'Finding',
    testcase: 'Test case',
};

function isActivePath(pathname: string | null, href: string): boolean {
    return !!pathname && (pathname === href || pathname.startsWith(href + '/'));
}

function SectionLabel({ children, expanded }: { children: ReactNode; expanded: boolean }) {
    if (!expanded) return <div className="mx-2 mb-1 border-t border-slate-800/60" aria-hidden />;
    return (
        <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            {children}
        </div>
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
    small?: boolean;
    /** Unseen marker: a dot after the label (on the icon when collapsed). */
    dot?: string;
}

function NavRow({ href, icon: Icon, label, hint, active, expanded, activeClass, badge, action, small, dot }: ItemProps) {
    const row = (
        <div className="group relative">
            <Link
                href={href}
                aria-label={dot ? `${label} (${dot})` : expanded ? undefined : label}
                className={cn(
                    'relative flex items-center gap-3 rounded-lg px-3 font-medium transition-colors',
                    small ? 'py-1.5 text-xs' : 'py-2 text-sm',
                    active
                        ? cn(activeClass ?? 'bg-primary hover:bg-primary/90 text-white', 'shadow-lg')
                        : 'text-slate-400 hover:bg-slate-800 hover:text-white',
                    expanded && action && 'pr-9',
                )}
            >
                <Icon className={cn('shrink-0', small ? 'h-4 w-4' : 'h-5 w-5')} />
                {expanded && (
                    <>
                        <span className="flex-1 truncate">{label}</span>
                        {badge && <Badge variant="secondary" className="ml-auto">{badge}</Badge>}
                        {dot && <span className="h-2 w-2 shrink-0 rounded-full bg-primary" aria-hidden />}
                    </>
                )}
                {!expanded && dot && (
                    <span className="absolute left-7 top-1 h-2 w-2 rounded-full bg-primary ring-2 ring-slate-900" aria-hidden />
                )}
            </Link>
            {expanded && action && (
                <button
                    type="button"
                    onClick={action.onClick}
                    aria-label={action.label}
                    title={action.label}
                    className={cn(
                        'absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-1 opacity-0 transition-opacity',
                        'focus-visible:opacity-100 group-hover:opacity-100',
                        active ? 'text-white/80 hover:bg-white/10 hover:text-white' : 'text-slate-500 hover:bg-slate-700 hover:text-white',
                    )}
                >
                    <action.icon className="h-3.5 w-3.5" />
                </button>
            )}
        </div>
    );
    if (expanded) return row;
    return (
        <Tooltip>
            <TooltipTrigger asChild>{row}</TooltipTrigger>
            <TooltipContent side="right" sideOffset={8}>
                {label}{(hint || dot) && <span className="ml-1 text-slate-400">· {hint ?? dot}</span>}
            </TooltipContent>
        </Tooltip>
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
    const { pins, toggle } = usePins();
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

    const pinNav = (href: string, title: string): PinnedItem => ({ kind: 'nav', key: href, label: title, href });

    return (
        <TooltipProvider delayDuration={150}>
            <nav className="space-y-4" aria-label="Main">
                {shownPins.length > 0 && (
                    <div className="space-y-1">
                        <SectionLabel expanded={expanded}>Pinned</SectionLabel>
                        {shownPins.map(p => {
                            const page = p.kind === 'nav' ? pages.get(p.href) : undefined;
                            const icon = page?.icon ?? (p.kind === 'nav' ? Pin : RECORD_ICONS[p.kind]);
                            const active = p.kind === 'nav' ? isActivePath(pathname, p.href) : pathname === p.href;
                            return (
                                <NavRow
                                    key={`${p.kind}:${p.key}`}
                                    href={p.href}
                                    icon={icon}
                                    label={page?.title ?? p.label}
                                    hint={p.kind === 'nav' ? undefined : RECORD_NOUN[p.kind]}
                                    active={active}
                                    activeClass={page?.plugin ? 'bg-emerald-600 hover:bg-emerald-700 text-white' : undefined}
                                    expanded={expanded}
                                    action={{ icon: PinOff, label: `Unpin ${page?.title ?? p.label}`, onClick: () => toggle(p) }}
                                />
                            );
                        })}
                    </div>
                )}

                {grouped.map(section => (
                    <div key={section.id} className="space-y-1">
                        <SectionLabel expanded={expanded}>{section.label}</SectionLabel>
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
                ))}

                {pluginItems.filter(p => !pinnedPages.has(p.path)).length > 0 && (
                    <div className="space-y-1">
                        <SectionLabel expanded={expanded}>Plugins</SectionLabel>
                        {pluginItems.filter(p => !pinnedPages.has(p.path)).map(item => (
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

                {expanded && recent.length > 0 && (
                    <div className="space-y-0.5">
                        <SectionLabel expanded={expanded}>Recent</SectionLabel>
                        {recent.map(r => (
                            <div key={`${r.kind}:${r.key}`} className="group relative">
                                <Link
                                    href={r.href}
                                    title={`${RECORD_NOUN[r.kind]}: ${r.label}`}
                                    className={cn(
                                        'flex items-center gap-3 rounded-lg py-1.5 pl-3 pr-14 text-xs transition-colors',
                                        pathname === r.href ? 'bg-slate-800 text-white' : 'text-slate-400 hover:bg-slate-800 hover:text-white',
                                    )}
                                >
                                    {(() => { const I = RECORD_ICONS[r.kind]; return <I className="h-4 w-4 shrink-0" />; })()}
                                    <span className="flex-1 truncate">{r.label}</span>
                                </Link>
                                <div className="absolute right-1 top-1/2 flex -translate-y-1/2 gap-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100">
                                    <button
                                        type="button"
                                        aria-label={`Pin ${r.label}`}
                                        title="Pin"
                                        onClick={() => toggle({ kind: r.kind, key: r.key, label: r.label, href: r.href })}
                                        className="rounded p-1 text-slate-500 hover:bg-slate-700 hover:text-white"
                                    >
                                        <Pin className="h-3.5 w-3.5" />
                                    </button>
                                    <button
                                        type="button"
                                        aria-label={`Remove ${r.label} from recent`}
                                        title="Remove from recent"
                                        onClick={() => forgetRecent(userId, r.kind, r.key)}
                                        className="rounded p-1 text-slate-500 hover:bg-slate-700 hover:text-white"
                                    >
                                        <X className="h-3.5 w-3.5" />
                                    </button>
                                </div>
                            </div>
                        ))}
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
