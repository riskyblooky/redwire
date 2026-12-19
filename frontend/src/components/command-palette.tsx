'use client';

/**
 * Global command palette — Cmd/Ctrl+K opens a fuzzy-searchable action
 * list, Linear/Slack-style. Actions cover:
 *
 *  - **Create**: new finding, test case, asset, note. When the current
 *    route is /engagements/<id>/*, the create actions target THAT
 *    engagement (pre-selecting it on the new-<resource> page).
 *    Otherwise they open the "new" page cold, letting the user pick.
 *  - **Saved views**: the caller's pinned saved views (findings / test
 *    cases / assets lists with their filters).
 *  - **Jump to engagement**: dynamic list from useEngagements(). Fuzzy
 *    filter across name + client name.
 *  - **Navigate**: top-level nav destinations (dashboard, engagements,
 *    calendar, planning, admin, profile, imports, help).
 *  - **Admin**: each admin tab the user can see (/admin?tab=<tab>).
 *  - **Search results**: once something is typed, the top global-search
 *    hits per kind (the same /search API and permissions as the search
 *    page), plus a row that opens the full results. Alt+Enter pins (or
 *    unpins) the highlighted record hit, or a Jump to engagement row,
 *    without opening it; the palette stays open and pinned rows show a
 *    filled pin.
 *  - **This page**: pin / unpin the page shown — its record (the latest
 *    mounted PinButton, lib/current-record.ts: a detail page, sheet or
 *    modal) or else its nav page. Alt+Shift+P does the same from anywhere,
 *    except while typing or behind a dialog that isn't the record's own.
 *
 * Vim-style two-key sequences work when the palette is CLOSED:
 *   N F  — new finding
 *   N T  — new test case
 *   N A  — new asset
 *   N N  — new note (in current engagement, else opens palette)
 *   G E  — go to engagements
 *   G H  — go to dashboard (home)
 *   G I  — go to imports
 *   G A  — go to admin
 *   G P  — go to profile
 *   G C  — go to calendar
 *   G L  — go to planning
 *
 * The sequence times out after 1200 ms of inactivity — a stray N or G
 * on its own does nothing.
 *
 * Mounted once at the DashboardLayout root so every authenticated page
 * gets it for free.
 */
import { useEffect, useMemo, useState, useRef, useCallback } from 'react';
import { useRouter, usePathname, useParams } from 'next/navigation';
import {
    CommandDialog,
    CommandInput,
    CommandList,
    CommandEmpty,
    CommandGroup,
    CommandItem,
    CommandSeparator,
    CommandShortcut,
} from '@/components/ui/command';
import { defaultFilter } from 'cmdk';
import { toast } from 'sonner';
import { usePins } from '@/lib/hooks/use-ui-preferences';
import { MAX_PINS, navPageFor, navPin, recordPin, searchHitPin, type PinnedItem } from '@/lib/sidebar';
import {
    PIN_HOTKEY_LABEL, currentRecordAnchor, isPinHotkey, pinHotkeyBlocked, useCurrentRecord,
} from '@/lib/current-record';
import { useEngagements } from '@/lib/hooks/use-engagements';
import { useGlobalSearch } from '@/lib/hooks/use-search';
import { savedViewHref, useSavedViews } from '@/lib/hooks/use-saved-views';
import { LIST_LABELS } from '@/lib/list-filters';
import { searchCategoryMeta } from '@/lib/search-categories';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { Spinner } from '@/components/ui/spinner';
import { TruncatedText, recordDetail } from '@/components/ui/record-label';
import { useAuthStore } from '@/stores/auth-store';
import { ADMIN_SURFACE_PERMISSIONS, ADMIN_TAB_ORDER, ADMIN_TAB_LABELS, adminTabHref, canSeeAdminTab } from '@/lib/admin-tabs';
import { useGlobalPermissions } from '@/lib/hooks/use-permissions';
import {
    LayoutDashboard,
    Briefcase,
    Calendar,
    GanttChart,
    Settings,
    User,
    Upload,
    HelpCircle,
    Bug,
    CheckSquare,
    Server,
    StickyNote,
    ArrowRight,
    Search,
    Bookmark,
    Pin,
    PinOff,
} from 'lucide-react';

/** cmdk value prefix of the "see all results" row (query last, so it ranks below the hits). */
const SEE_ALL = 'see all search results ';

/** cmdk's fuzzy scoring, except search hits (already matched by the server)
 *  score just below a good command match and "see all" ranks last. */
const SEARCH_HIT = 'search-hit ';
function paletteFilter(value: string, search: string, keywords?: string[]): number {
    if (value.startsWith(SEE_ALL)) return 0.01;
    if (value.startsWith(SEARCH_HIT)) return 0.5;
    return defaultFilter(value, search, keywords);
}

/** cmdk value of a Jump to engagement row. */
const engagementValue = (eng: { name: string; client: string }) => `${eng.name} ${eng.client}`;

/** Sniff the current engagement id from /engagements/[id]/* URLs. */
function useCurrentEngagementId(): string | null {
    const pathname = usePathname() || '';
    const params = useParams() as Record<string, string | string[]> | null;
    // useParams handles the [id] segment when we're on an engagement route.
    if (pathname.startsWith('/engagements/') && params?.id) {
        const raw = Array.isArray(params.id) ? params.id[0] : params.id;
        // Guard against the "new" and list routes which don't have a real id.
        if (raw && raw !== 'new') return raw;
    }
    return null;
}

/**
 * Two-key sequence tracker. Listens on document keydown; when a
 * "leader" key (n or g) is pressed while nothing typable is focused,
 * we start a short timer and watch for the second key.
 *
 * ``onSequence`` gets called with the joined pair (e.g. "nf", "ge").
 * Return true to indicate a match was consumed; on match we swallow
 * the follow-up so it doesn't leak into any focused input.
 */
function useKeySequences(onSequence: (combo: string) => boolean) {
    const bufferRef = useRef<string | null>(null);
    const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

    const clear = useCallback(() => {
        bufferRef.current = null;
        if (timerRef.current) {
            clearTimeout(timerRef.current);
            timerRef.current = null;
        }
    }, []);

    useEffect(() => {
        const isTypableTarget = (t: EventTarget | null): boolean => {
            if (!(t instanceof HTMLElement)) return false;
            const tag = t.tagName;
            if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
            if (t.isContentEditable) return true;
            return false;
        };
        const onKey = (e: KeyboardEvent) => {
            // Ignore modifier chords — those are for the palette open + real hotkeys.
            if (e.metaKey || e.ctrlKey || e.altKey) return;
            // Ignore when the user is typing into an input.
            if (isTypableTarget(e.target)) return;
            const k = e.key.toLowerCase();
            if (!bufferRef.current) {
                if (k === 'n' || k === 'g') {
                    bufferRef.current = k;
                    timerRef.current = setTimeout(clear, 1200);
                }
                return;
            }
            // Second key
            const combo = bufferRef.current + k;
            const consumed = onSequence(combo);
            if (consumed) {
                e.preventDefault();
            }
            clear();
        };
        document.addEventListener('keydown', onKey);
        return () => {
            document.removeEventListener('keydown', onKey);
            clear();
        };
    }, [onSequence, clear]);
}

/** A nav page the user can see (the sidebar's list), for "Pin this page". */
export interface PaletteNavPage { href: string; title: string }

export function CommandPalette({ open: openProp, onOpenChange, navPages = [] }: {
    open?: boolean; onOpenChange?: (o: boolean) => void; navPages?: PaletteNavPage[];
} = {}) {
    const [internalOpen, setInternalOpen] = useState(false);
    const isControlled = openProp !== undefined;
    const open = isControlled ? (openProp as boolean) : internalOpen;
    const setOpen = useCallback((next: boolean) => {
        onOpenChange?.(next);
        if (!isControlled) setInternalOpen(next);
    }, [onOpenChange, isControlled]);
    const openRef = useRef(open);
    openRef.current = open;

    const router = useRouter();
    const engagementId = useCurrentEngagementId();
    const { data: engagements = [] } = useEngagements();
    const { data: savedViews = [] } = useSavedViews(undefined, open);
    const pinnedViews = useMemo(() => savedViews.filter((v) => v.pinned), [savedViews]);
    // Same page permissions as the sidebar tabs.
    const { data: myPerms = [] } = useGlobalPermissions();
    const canCalendar = myPerms.includes('calendar_view');
    const canPlanning = myPerms.includes('planning_view');
    // Admin: the sidebar's rule (admin-settings reader, or any admin-surface permission).
    const readsAdmin = useAuthStore((st) => !!st.user?.reads_admin_settings);
    const canSeeAdmin = readsAdmin || myPerms.some((p) => ADMIN_SURFACE_PERMISSIONS.includes(p));
    // Each admin tab, gated as the admin page gates its tab bar.
    const adminTabs = useMemo(
        () => (canSeeAdmin ? ADMIN_TAB_ORDER.filter((t) => canSeeAdminTab(t, readsAdmin, myPerms)) : []),
        [canSeeAdmin, readsAdmin, myPerms],
    );

    // Cmd/Ctrl+K toggle.
    useEffect(() => {
        const onKey = (e: KeyboardEvent) => {
            if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
                e.preventDefault();
                setOpen(!openRef.current);
            }
        };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, [setOpen]);

    // Navigation helpers. When engagementId is set (current route is inside
    // an engagement), create-shortcuts pre-scope to it.
    const go = useCallback(
        (href: string) => {
            router.push(href);
            setOpen(false);
        },
        [router, setOpen],
    );

    const newFinding = useCallback(() => {
        go(engagementId ? `/findings/new?engagementId=${engagementId}` : '/findings/new');
    }, [go, engagementId]);
    const newTestCase = useCallback(() => {
        go(engagementId ? `/testcases/new?engagementId=${engagementId}` : '/testcases/new');
    }, [go, engagementId]);
    const newAsset = useCallback(() => {
        go(engagementId ? `/assets/new?engagementId=${engagementId}` : '/assets/new');
    }, [go, engagementId]);
    const newNote = useCallback(() => {
        // Notes only make sense scoped to an engagement — open the palette
        // when no engagement context so the user can pick one.
        if (engagementId) {
            go(`/engagements/${engagementId}?tab=notes`);
        } else {
            setOpen(true);
        }
    }, [go, engagementId, setOpen]);

    // ── Pinning ─────────────────────────────────────────────────────────
    const pathname = usePathname();
    const { isPinned: pinIsOn, toggle: togglePinRaw, loaded: pinsLoaded, pins } = usePins();
    const currentRecord = useCurrentRecord();
    // What "Pin this page" pins: the record shown, else the nav page.
    const pageTarget = useMemo<PinnedItem | null>(() => {
        if (currentRecord) {
            return recordPin(currentRecord.kind, currentRecord.id, currentRecord.label, {
                engagementId: currentRecord.engagementId, engagementName: currentRecord.engagementName,
            });
        }
        const page = navPageFor(pathname, navPages);
        return page ? navPin(page.href, page.title) : null;
    }, [currentRecord, pathname, navPages]);
    const pageTargetPinned = !!pageTarget && pinIsOn(pageTarget);
    /** Toggle a pin and say what happened (the sidebar may be collapsed or
     *  the palette in the way); a full list gets usePins' own error. */
    const togglePin = useCallback((item: PinnedItem) => {
        if (!pinsLoaded) return;
        const was = pinIsOn(item);
        togglePinRaw(item);
        if (!was && pins.length >= MAX_PINS) return;
        toast.success(was ? `Unpinned “${item.label}”` : `Pinned “${item.label}” to the sidebar`);
    }, [pinsLoaded, pinIsOn, togglePinRaw, pins.length]);
    const pageTargetRef = useRef(pageTarget);
    pageTargetRef.current = pageTarget;
    const togglePinRef = useRef(togglePin);
    togglePinRef.current = togglePin;

    // Alt+Shift+P: pin / unpin the page shown. Quiet while typing, and behind
    // a dialog unless that dialog shows the record (a detail sheet / modal).
    // The palette handles it itself while open (it's a dialog too).
    useEffect(() => {
        const onKey = (e: KeyboardEvent) => {
            if (!isPinHotkey(e) || e.repeat || openRef.current) return;
            const dialogs = document.querySelectorAll('[role="dialog"], [role="alertdialog"]');
            if (pinHotkeyBlocked(e.target as Element | null, dialogs, currentRecordAnchor())) return;
            const target = pageTargetRef.current;
            if (!target) return;
            e.preventDefault();
            togglePinRef.current(target);
        };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, []);

    // Two-letter sequences. Only fire when palette is closed — otherwise
    // typing "n" while searching in the palette would be captured.
    useKeySequences((combo) => {
        if (open) return false;
        switch (combo) {
            case 'nf': newFinding(); return true;
            case 'nt': newTestCase(); return true;
            case 'na': newAsset(); return true;
            case 'nn': newNote(); return true;
            case 'ge': go('/engagements'); return true;
            case 'gh': go('/dashboard'); return true;
            case 'gi': go('/imports'); return true;
            case 'ga': if (!canSeeAdmin) return false; go('/admin'); return true;
            case 'gp': go('/profile'); return true;
            case 'gc': if (!canCalendar) return false; go('/calendar'); return true;
            case 'gl': if (!canPlanning) return false; go('/planning'); return true;
        }
        return false;
    });

    // Global search: the top hits per kind for what's typed (paletteFilter
    // keeps them; the server already decided they match).
    const [query, setQuery] = useState('');
    useEffect(() => { if (!open) setQuery(''); }, [open]);
    const debouncedQuery = useDebounce(query.trim(), 250);
    const { data: search, isFetching: searching } = useGlobalSearch(open ? debouncedQuery : '', 'relevance', 3);
    const searchHits = useMemo(
        () => (search && search.query === debouncedQuery ? search.results : [])
            .flatMap((cat) => cat.items.map((item) => ({ ...item, category: cat.category }))),
        [search, debouncedQuery],
    );
    // Hits arrive after cmdk has selected a row, and cmdk keeps it. When
    // that row is only "see all results" or a weak fuzzy command match, move
    // the selection to the top hit so Enter opens it; a command that matches
    // what's typed keeps the selection.
    const [selected, setSelected] = useState('');
    const queryRef = useRef(query);
    queryRef.current = query;
    const topHit = searchHits[0] ? `${SEARCH_HIT}${searchHits[0].category} ${searchHits[0].id}` : '';
    const onPaletteKeyDown = (e: React.KeyboardEvent) => {
        // Alt+Enter: pin / unpin the highlighted record (a search hit or an
        // engagement under Jump to engagement); the palette stays open.
        if (e.key === 'Enter' && e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
            e.preventDefault();
            const pin = itemPins.get(selected);
            if (pin) togglePin(pin);
            else if (selected.startsWith(SEARCH_HIT)) toast.info("This kind of result can't be pinned");
            return;
        }
        if (isPinHotkey(e.nativeEvent) && pageTarget) {
            e.preventDefault();
            togglePin(pageTarget);
        }
    };
    useEffect(() => {
        // Weak (fuzzy-only) command matches give way too; a hit scores 0.5.
        if (topHit) setSelected((cur) => (!cur || paletteFilter(cur, queryRef.current) < 0.5 ? topHit : cur));
    }, [topHit]);

    // Cache-friendly derivations
    const engagementItems = useMemo(
        () => engagements.slice(0, 30).map((e) => ({
            id: e.id,
            name: e.name,
            client: e.client_name || '',
        })),
        [engagements],
    );
    // Pinnable rows by cmdk value, for Alt+Enter: search hits and engagements.
    const itemPins = useMemo(() => {
        const m = new Map<string, PinnedItem>();
        for (const eng of engagementItems) m.set(engagementValue(eng), recordPin('engagement', eng.id, eng.name));
        for (const hit of searchHits) {
            const pin = searchHitPin(hit);
            if (pin) m.set(`${SEARCH_HIT}${hit.category} ${hit.id}`, pin);
        }
        return m;
    }, [engagementItems, searchHits]);
    const selectedPin = itemPins.get(selected);

    return (
        <CommandDialog open={open} onOpenChange={setOpen} commandProps={{ value: selected, onValueChange: setSelected, filter: paletteFilter, onKeyDown: onPaletteKeyDown }}>
            <CommandInput placeholder="Type a command or search…" value={query} onValueChange={setQuery} />
            <CommandList>
                <CommandEmpty>{searching ? 'Searching…' : 'No results.'}</CommandEmpty>


                <CommandGroup heading="Create">
                    <CommandItem onSelect={newFinding}>
                        <Bug />
                        <span>New Finding{engagementId && <span className="text-slate-500"> in current engagement</span>}</span>
                        <CommandShortcut>N F</CommandShortcut>
                    </CommandItem>
                    <CommandItem onSelect={newTestCase}>
                        <CheckSquare />
                        <span>New Test Case{engagementId && <span className="text-slate-500"> in current engagement</span>}</span>
                        <CommandShortcut>N T</CommandShortcut>
                    </CommandItem>
                    <CommandItem onSelect={newAsset}>
                        <Server />
                        <span>New Asset{engagementId && <span className="text-slate-500"> in current engagement</span>}</span>
                        <CommandShortcut>N A</CommandShortcut>
                    </CommandItem>
                    {engagementId && (
                        <CommandItem onSelect={newNote}>
                            <StickyNote />
                            <span>Open Notes on current engagement</span>
                            <CommandShortcut>N N</CommandShortcut>
                        </CommandItem>
                    )}
                </CommandGroup>

                <CommandSeparator />

                {pageTarget && (
                    <>
                        <CommandGroup heading="This page">
                            <CommandItem
                                // Stable across pin / unpin, so the highlight stays put.
                                value={`this page pin unpin sidebar ${pageTarget.label}`}
                                keywords={['pin', 'unpin', 'sidebar', 'bookmark']}
                                disabled={!pinsLoaded}
                                onSelect={() => { togglePin(pageTarget); setOpen(false); }}
                            >
                                {pageTargetPinned ? <PinOff /> : <Pin />}
                                <TruncatedText
                                    text={pageTargetPinned ? `Unpin “${pageTarget.label}” from sidebar` : `Pin “${pageTarget.label}” to sidebar`}
                                    className="flex-1"
                                    side="right"
                                />
                                <CommandShortcut>{PIN_HOTKEY_LABEL}</CommandShortcut>
                            </CommandItem>
                        </CommandGroup>
                        <CommandSeparator />
                    </>
                )}

                {pinnedViews.length > 0 && (
                    <>
                        <CommandGroup heading="Saved views">
                            {pinnedViews.map((v) => (
                                <CommandItem
                                    key={v.id}
                                    value={`saved view ${v.name} ${LIST_LABELS[v.resource]} ${v.id}`}
                                    onSelect={() => go(savedViewHref(v))}
                                >
                                    <Bookmark />
                                    <TruncatedText text={v.name} className="flex-1" side="right" />
                                    <span className="text-xs text-slate-500 ml-2 shrink-0">{LIST_LABELS[v.resource]}</span>
                                </CommandItem>
                            ))}
                        </CommandGroup>
                        <CommandSeparator />
                    </>
                )}

                {engagementItems.length > 0 && (
                    <>
                        <CommandGroup heading="Jump to engagement">
                            {engagementItems.map((eng) => (
                                <CommandItem
                                    key={eng.id}
                                    // Include the client name in the value so cmdk's built-in
                                    // fuzzy matcher can filter on "novatech" or "acme" too.
                                    value={engagementValue(eng)}
                                    onSelect={() => go(`/engagements/${eng.id}`)}
                                >
                                    <Briefcase />
                                    <TruncatedText text={eng.name} detail={recordDetail('Engagement', eng.client)} className="flex-1" side="right" />
                                    {pinIsOn({ kind: 'engagement', key: eng.id }) && <Pin aria-label="Pinned" className="ml-2 h-3.5! w-3.5! shrink-0 fill-current text-primary" />}
                                    {eng.client && (
                                        <TruncatedText text={eng.client} className="ml-2 max-w-[40%] text-xs text-slate-500" side="right" />
                                    )}
                                    <ArrowRight className="text-slate-600" />
                                </CommandItem>
                            ))}
                        </CommandGroup>
                        <CommandSeparator />
                    </>
                )}

                <CommandGroup heading="Navigate">
                    <CommandItem onSelect={() => go('/dashboard')}>
                        <LayoutDashboard />
                        <span>Dashboard</span>
                        <CommandShortcut>G H</CommandShortcut>
                    </CommandItem>
                    <CommandItem onSelect={() => go('/engagements')}>
                        <Briefcase />
                        <span>Engagements</span>
                        <CommandShortcut>G E</CommandShortcut>
                    </CommandItem>
                    {canCalendar && (
                        <CommandItem onSelect={() => go('/calendar')}>
                            <Calendar />
                            <span>Calendar</span>
                            <CommandShortcut>G C</CommandShortcut>
                        </CommandItem>
                    )}
                    {canPlanning && (
                        <CommandItem onSelect={() => go('/planning')}>
                            <GanttChart />
                            <span>Planning</span>
                            <CommandShortcut>G L</CommandShortcut>
                        </CommandItem>
                    )}
                    <CommandItem onSelect={() => go('/imports')}>
                        <Upload />
                        <span>Import Scanner Output</span>
                        <CommandShortcut>G I</CommandShortcut>
                    </CommandItem>
                    {canSeeAdmin && (
                        <CommandItem onSelect={() => go('/admin')}>
                            <Settings />
                            <span>Admin Settings</span>
                            <CommandShortcut>G A</CommandShortcut>
                        </CommandItem>
                    )}
                    <CommandItem onSelect={() => go('/profile')}>
                        <User />
                        <span>Profile</span>
                        <CommandShortcut>G P</CommandShortcut>
                    </CommandItem>
                    <CommandItem onSelect={() => window.open('/', '_blank')}>
                        <HelpCircle />
                        <span>Help / Docs</span>
                    </CommandItem>
                </CommandGroup>
                {adminTabs.length > 0 && (
                    <>
                        <CommandSeparator />
                        <CommandGroup heading="Admin">
                            {adminTabs.map((t) => (
                                <CommandItem
                                    key={t}
                                    value={`admin ${ADMIN_TAB_LABELS[t] ?? t} ${t}`}
                                    onSelect={() => go(adminTabHref(t))}
                                >
                                    <Settings />
                                    <span className="flex-1">Admin › {ADMIN_TAB_LABELS[t] ?? t}</span>
                                </CommandItem>
                            ))}
                        </CommandGroup>
                    </>
                )}
                {/* Last: cmdk doesn't re-rank a group that mounts while typing, so a
                    command matching what's typed stays first and keeps Enter. */}
                {query.trim() && (
                    <>
                        <CommandSeparator />
                        <CommandGroup heading="Search results">
                            {searchHits.map((hit) => {
                                const meta = searchCategoryMeta(hit.category);
                                const Icon = meta.icon;
                                const hitValue = `${SEARCH_HIT}${hit.category} ${hit.id}`;
                                const hitPin = itemPins.get(hitValue);
                                const hitPinned = !!hitPin && pinIsOn(hitPin);
                                return (
                                    <CommandItem
                                        key={`${hit.category}:${hit.id}`}
                                        value={hitValue}
                                        onSelect={() => go(hit.url)}
                                    >
                                        <Icon className={meta.color} />
                                        <TruncatedText
                                            text={hit.title}
                                            detail={recordDetail(meta.singularLabel, hit.engagement_name)}
                                            className="flex-1"
                                            side="right"
                                        />
                                        {hitPinned && <Pin aria-label="Pinned" className="ml-2 h-3.5! w-3.5! shrink-0 fill-current text-primary" />}
                                        <span className="text-xs text-slate-500 ml-2 shrink-0">{meta.singularLabel}</span>
                                    </CommandItem>
                                );
                            })}
                            <CommandItem
                                value={`${SEE_ALL}${query}`}
                                onSelect={() => go(`/search?q=${encodeURIComponent(query.trim())}`)}
                            >
                                {searching ? <Spinner className="h-5 w-5" /> : <Search />}
                                <span className="flex-1 truncate">See all results for &ldquo;{query.trim()}&rdquo;</span>
                                <ArrowRight className="text-slate-600" />
                            </CommandItem>
                        </CommandGroup>
                    </>
                )}
            </CommandList>
            {/* Key hints: Alt+Enter shows on a row it can pin. */}
            <div className="flex items-center justify-end gap-3 border-t border-border px-3 py-1.5 text-[11px] text-muted-foreground">
                <span><kbd className="font-mono">Enter</kbd> open</span>
                {selectedPin && <span><kbd className="font-mono">Alt+Enter</kbd> {pinIsOn(selectedPin) ? 'unpin from' : 'pin to'} sidebar</span>}
                {pageTarget && <span><kbd className="font-mono">{PIN_HOTKEY_LABEL}</kbd> {pageTargetPinned ? 'unpin' : 'pin'} this page</span>}
            </div>
        </CommandDialog>
    );
}
