'use client';

/**
 * /help — the in-app guides (backend/help/*.md via /help/docs).
 *
 * - `?doc=<slug>` picks the guide, `#<anchor>` the section: anchors come from
 *   the backend's parse of the guide (HelpDoc.sections) and are stamped onto
 *   the rendered headings here, so deep links, the TOC and search hits agree.
 * - The left rail lists the guides and the current guide's table of contents
 *   (sticky on wide screens, highlighting the section being read).
 * - Search covers every guide the user may read (/help/search; the admin and
 *   plugin guides stay gated server-side) and jumps to the matching section.
 */

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams, useRouter } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { useHelpDocs, useHelpDoc, useHelpSearch, type HelpSearchHit } from '@/lib/hooks/use-help';
import { MarkdownPreview } from '@/components/ui/markdown-editor';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { ArrowLeft, BookOpen, FileQuestion, Link2, Search, Shield, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/empty-state';
import { QueryError, queryErrorDetail } from '@/components/ui/query-error';
import { cn, pluralize } from '@/lib/utils';
import { PageLoader, Spinner } from '@/components/ui/spinner';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { activeAnchor, helpHref, highlightParts, matchHeadingAnchors, tocEntries } from '@/lib/help';
import { copyText } from '@/lib/clipboard';
import { toast } from 'sonner';

const HEADINGS = '.wmde-markdown h1, .wmde-markdown h2, .wmde-markdown h3';

function currentHash(): string | null {
    if (typeof window === 'undefined') return null;
    const h = window.location.hash.replace(/^#/, '');
    try { return h ? decodeURIComponent(h) : null; } catch { return h || null; }
}

function Highlighted({ text, query }: { text: string; query: string }) {
    return (
        <>
            {highlightParts(text, query).map((p, i) => p.hit
                ? <mark key={i} className="rounded-sm bg-primary/25 px-0.5 text-foreground">{p.text}</mark>
                : <span key={i}>{p.text}</span>)}
        </>
    );
}

function SearchResults({ query, hits, loading, error, onRetry, onOpen }: {
    query: string;
    hits: HelpSearchHit[] | undefined;
    loading: boolean;
    error: unknown;
    onRetry: () => void;
    onOpen: (hit: HelpSearchHit) => void;
}) {
    if (error) return <QueryError title="Search failed" error={error} onRetry={onRetry} />;
    if (!hits) return <PageLoader className="py-12" />;
    if (!hits.length) {
        return <EmptyState icon={Search} title="No matches"
            description={`Nothing in the guides you can read mentions "${query}". Try fewer or different words.`} />;
    }
    return (
        <div className="space-y-1">
            <p className="mb-2 flex items-center gap-2 text-xs text-muted-foreground">
                {hits.length} {pluralize(hits.length, 'section')} match
                {loading && <Spinner size="sm" />}
            </p>
            <ul className="divide-y divide-slate-800">
                {hits.map(h => (
                    <li key={`${h.doc}#${h.anchor}`}>
                        <a
                            href={helpHref(h.doc, h.anchor)}
                            onClick={e => { e.preventDefault(); onOpen(h); }}
                            className="block rounded-md px-2 py-3 transition-colors hover:bg-accent/50"
                        >
                            <div className="flex flex-wrap items-baseline gap-x-2 text-sm">
                                <span className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">{h.doc_title}</span>
                                <span className="font-semibold text-foreground"><Highlighted text={h.heading} query={query} /></span>
                            </div>
                            {h.snippet && (
                                <p className="mt-1 line-clamp-3 text-xs leading-relaxed text-slate-400">
                                    <Highlighted text={h.snippet} query={query} />
                                </p>
                            )}
                        </a>
                    </li>
                ))}
            </ul>
        </div>
    );
}

function HelpInner() {
    const searchParams = useSearchParams();
    const router = useRouter();
    const docsQuery = useHelpDocs();
    const { data: docs = [], isLoading: loadingDocs } = docsQuery;
    const requested = searchParams?.get('doc');
    const slug = requested || docs[0]?.slug || null;
    const docQuery = useHelpDoc(slug);
    const { data: doc, isLoading: loadingDoc } = docQuery;
    const docStatus = (docQuery.error as { response?: { status?: number } } | null)?.response?.status;

    const [query, setQuery] = useState('');
    const debounced = useDebounce(query, 250);
    // Clearing the box ends the search at once (not after the debounce).
    const searching = debounced.trim().length >= 2 && query.trim().length >= 2;
    const searchQuery = useHelpSearch(searching ? debounced : '');

    const contentRef = useRef<HTMLDivElement>(null);
    const tocRef = useRef<HTMLElement>(null);
    // Anchors stamped onto the rendered headings of `stamped.slug`.
    const [stamped, setStamped] = useState<{ slug: string; anchors: string[] } | null>(null);
    const [pendingAnchor, setPendingAnchor] = useState<string | null>(null);
    const [active, setActive] = useState<string | null>(null);

    const toc = useMemo(() => tocEntries(doc?.sections ?? []), [doc]);
    const tocAnchors = useMemo(() => new Set(toc.map(s => s.anchor)), [toc]);

    // The URL's #section on arrival, and on back/forward between sections.
    useEffect(() => {
        setPendingAnchor(currentHash());
        const onHash = () => setPendingAnchor(currentHash());
        window.addEventListener('hashchange', onHash);
        window.addEventListener('popstate', onHash);
        return () => {
            window.removeEventListener('hashchange', onHash);
            window.removeEventListener('popstate', onHash);
        };
    }, []);

    // Stamp the backend's anchors onto the headings once the Markdown has
    // rendered (the preview mounts a tick after the data arrives).
    useEffect(() => {
        const root = contentRef.current;
        if (!root || !doc) return;
        const stamp = () => {
            const els = Array.from(root.querySelectorAll<HTMLElement>(HEADINGS));
            if (!els.length) return false;
            const anchors = matchHeadingAnchors(els.map(el => el.textContent ?? ''), doc.sections);
            const done: string[] = [];
            els.forEach((el, i) => {
                const a = anchors[i];
                if (!a) return;
                el.id = a;
                el.classList.add('scroll-mt-6');
                el.title = 'Copy a link to this section';
                done.push(a);
            });
            setStamped({ slug: doc.slug, anchors: done });
            return true;
        };
        if (stamp()) return;
        const obs = new MutationObserver(() => { if (stamp()) obs.disconnect(); });
        obs.observe(root, { childList: true, subtree: true });
        return () => obs.disconnect();
    }, [doc]);

    const scrollTo = useCallback((anchor: string, smooth = true) => {
        const el = document.getElementById(anchor);
        if (!el) return false;
        el.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'start' });
        setActive(tocAnchors.has(anchor) ? anchor : null);
        return true;
    }, [tocAnchors]);

    // Go to the pending section once this guide's headings carry anchors.
    useEffect(() => {
        if (!pendingAnchor || !doc || stamped?.slug !== doc.slug || searching) return;
        if (scrollTo(pendingAnchor, false) || stamped.anchors.length) setPendingAnchor(null);
    }, [pendingAnchor, stamped, doc, scrollTo, searching]);

    // Scroll-spy: the section whose heading last passed the top of the view.
    useEffect(() => {
        if (!doc || stamped?.slug !== doc.slug || searching) return;
        const anchors = stamped.anchors.filter(a => tocAnchors.has(a));
        let frame = 0;
        const update = () => {
            frame = 0;
            // Headings are measured from the viewport; the page scrolls in
            // <main>, below the top bar.
            const rootTop = contentRef.current?.closest('main')?.getBoundingClientRect().top ?? 0;
            const tops = anchors
                .map(a => ({ anchor: a, top: document.getElementById(a)?.getBoundingClientRect().top ?? Infinity }))
                .filter(t => Number.isFinite(t.top));
            setActive(activeAnchor(tops, rootTop + 80));
        };
        const onScroll = () => { if (!frame) frame = requestAnimationFrame(update); };
        update();
        document.addEventListener('scroll', onScroll, { capture: true, passive: true });
        return () => {
            document.removeEventListener('scroll', onScroll, { capture: true });
            if (frame) cancelAnimationFrame(frame);
        };
    }, [stamped, doc, tocAnchors, searching]);

    // Keep the highlighted TOC entry visible inside the sticky rail.
    useEffect(() => {
        const nav = tocRef.current;
        const item = active ? nav?.querySelector<HTMLElement>(`[data-anchor="${CSS.escape(active)}"]`) : null;
        if (!nav || !item) return;
        if (item.offsetTop < nav.scrollTop || item.offsetTop + item.offsetHeight > nav.scrollTop + nav.clientHeight) {
            nav.scrollTop = item.offsetTop - nav.clientHeight / 2;
        }
    }, [active]);

    const select = (s: string) => {
        setQuery('');
        setPendingAnchor(null);
        router.push(helpHref(s), { scroll: false });
        contentRef.current?.closest('main')?.scrollTo({ top: 0 });
    };

    const goToSection = (anchor: string) => {
        if (!doc) return;
        window.history.replaceState(window.history.state, '', helpHref(doc.slug, anchor));
        scrollTo(anchor);
    };

    const openHit = (hit: HelpSearchHit) => {
        setQuery('');
        setPendingAnchor(hit.anchor);
        if (doc && hit.doc === doc.slug) {
            window.history.pushState(null, '', helpHref(hit.doc, hit.anchor));
        } else {
            router.push(helpHref(hit.doc, hit.anchor), { scroll: false });
        }
    };

    const copyLink = (anchor: string) => {
        if (!doc) return;
        void copyText(`${window.location.origin}${helpHref(doc.slug, anchor)}`).then(ok => {
            if (ok) toast.success('Link to this section copied');
        });
    };

    return (
        <DashboardLayout>
            <style>{`
                .help-doc :is(h2, h3)[id] { cursor: pointer; }
                .help-doc :is(h2, h3)[id]::after { content: '#'; margin-left: 0.4em; opacity: 0; color: var(--color-primary); }
                .help-doc :is(h2, h3)[id]:hover::after { opacity: 0.7; }
            `}</style>
            <PageShell width="wide">
                <PageHeader icon={BookOpen} title="Help & Guides" subtitle="Documentation for using and administering RedWire." />

                <div className="relative max-w-xl">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                    <Input
                        value={query}
                        onChange={e => setQuery(e.target.value)}
                        onKeyDown={e => { if (e.key === 'Escape') setQuery(''); }}
                        placeholder="Search the guides…"
                        aria-label="Search the guides"
                        maxLength={200}
                        className="pl-9 pr-9"
                    />
                    {query && (
                        <button onClick={() => setQuery('')} aria-label="Clear search"
                            className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-muted-foreground hover:bg-accent hover:text-foreground">
                            <X className="h-3.5 w-3.5" />
                        </button>
                    )}
                </div>

                <div className="grid gap-6 lg:grid-cols-4">
                    {/* Rail: guides + this guide's contents */}
                    <aside className="space-y-4 lg:sticky lg:top-6 lg:col-span-1 lg:flex lg:max-h-[calc(100vh-8rem)] lg:flex-col lg:self-start">
                        <div className="space-y-1.5">
                            {loadingDocs ? (
                                <PageLoader size="lg" className="py-8" />
                            ) : docsQuery.isError ? (
                                <QueryError compact title="Couldn't load the guides" error={docsQuery.error}
                                    onRetry={() => { void docsQuery.refetch(); }} />
                            ) : (
                                docs.map(d => (
                                    <button
                                        key={d.slug}
                                        onClick={() => select(d.slug)}
                                        className={cn(
                                            'w-full rounded-lg border px-3 py-2 text-left transition-colors',
                                            d.slug === slug && !searching
                                                ? 'border-primary/40 bg-primary/5'
                                                : 'border-slate-800 bg-slate-900/50 hover:border-slate-700',
                                        )}
                                    >
                                        <div className="flex items-center gap-1.5">
                                            <span className="text-sm font-semibold text-white">{d.title}</span>
                                            {d.admin_only && <Shield className="h-3 w-3 text-amber-400" />}
                                        </div>
                                        <p className="mt-0.5 text-[11px] leading-snug text-slate-500">{d.description}</p>
                                    </button>
                                ))
                            )}
                        </div>

                        {doc && toc.length > 0 && !searching && (
                            <>
                                {/* Narrow screens: a jump menu instead of the long list */}
                                <select
                                    aria-label="Jump to section"
                                    className="w-full rounded-md border border-slate-800 bg-slate-900 px-2 py-1.5 text-sm text-slate-300 lg:hidden"
                                    value={active ?? ''}
                                    onChange={e => { if (e.target.value) goToSection(e.target.value); }}
                                >
                                    <option value="">Jump to section…</option>
                                    {toc.map(s => (
                                        <option key={s.anchor} value={s.anchor}>{s.level === 3 ? '   ' : ''}{s.title}</option>
                                    ))}
                                </select>
                                <div className="hidden min-h-0 lg:flex lg:flex-col">
                                    <div className="mb-1.5 flex items-center justify-between px-2">
                                        <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">On this page</p>
                                        {active && (
                                            <button onClick={() => copyLink(active)} title="Copy a link to the current section"
                                                aria-label="Copy a link to the current section"
                                                className="rounded p-1 text-muted-foreground hover:bg-accent hover:text-foreground">
                                                <Link2 className="h-3.5 w-3.5" />
                                            </button>
                                        )}
                                    </div>
                                    <nav ref={tocRef} aria-label="Table of contents" className="relative min-h-0 overflow-y-auto pr-1">
                                        <ul className="space-y-px border-l border-slate-800">
                                            {toc.map(s => (
                                                <li key={s.anchor}>
                                                    <a
                                                        href={helpHref(doc.slug, s.anchor)}
                                                        data-anchor={s.anchor}
                                                        aria-current={active === s.anchor ? 'location' : undefined}
                                                        onClick={e => { e.preventDefault(); goToSection(s.anchor); }}
                                                        className={cn(
                                                            '-ml-px block border-l py-1 pr-2 text-[13px] leading-snug transition-colors',
                                                            s.level === 3 ? 'pl-6' : 'pl-3',
                                                            active === s.anchor
                                                                ? 'border-primary font-medium text-primary'
                                                                : 'border-transparent text-slate-400 hover:border-slate-600 hover:text-slate-200',
                                                        )}
                                                    >
                                                        {s.title}
                                                    </a>
                                                </li>
                                            ))}
                                        </ul>
                                    </nav>
                                </div>
                            </>
                        )}
                    </aside>

                    {/* Content */}
                    <div className="min-w-0 lg:col-span-3">
                        <Card className="border-slate-800 bg-slate-900/50">
                            <CardContent className="p-6">
                                {searching && (
                                    <SearchResults
                                        query={debounced.trim()}
                                        hits={searchQuery.data}
                                        loading={searchQuery.isFetching}
                                        error={searchQuery.isError ? searchQuery.error : null}
                                        onRetry={() => { void searchQuery.refetch(); }}
                                        onOpen={openHit}
                                    />
                                )}
                                {docQuery.isError ? (
                                    searching ? null : docStatus === 404 || docStatus === 403 ? (
                                        <EmptyState
                                            icon={FileQuestion}
                                            title={docStatus === 403 ? "You can't read this guide" : 'Guide not found'}
                                            description={docStatus === 403
                                                ? queryErrorDetail(docQuery.error)
                                                : `There's no guide called "${requested ?? slug}".`}
                                            action={<Button size="sm" variant="outline" onClick={() => router.push('/help')}>
                                                <ArrowLeft className="mr-1.5 h-3.5 w-3.5" /> Back to Help
                                            </Button>}
                                        />
                                    ) : (
                                        <QueryError title="Couldn't load this guide" error={docQuery.error}
                                            onRetry={() => { void docQuery.refetch(); }} />
                                    )
                                ) : doc ? (
                                    // Kept mounted (hidden) while searching, so its anchors and
                                    // the reading position survive a search.
                                    <div ref={contentRef} className={cn('help-doc relative', searching && 'hidden')}
                                        onClick={e => {
                                            // Clicking a section heading links to it (URL + clipboard).
                                            const heading = (e.target as HTMLElement).closest<HTMLElement>('h2[id], h3[id]');
                                            if (heading && !(e.target as HTMLElement).closest('a')) {
                                                goToSection(heading.id);
                                                copyLink(heading.id);
                                            }
                                        }}>
                                        <MarkdownPreview value={doc.content} />
                                    </div>
                                ) : searching ? null : loadingDocs || loadingDoc ? (
                                    <PageLoader className="py-16" />
                                ) : docsQuery.isError ? (
                                    <QueryError title="Couldn't load the guides" error={docsQuery.error}
                                        onRetry={() => { void docsQuery.refetch(); }} />
                                ) : (
                                    <EmptyState icon={BookOpen} title="No guides available" />
                                )}
                            </CardContent>
                        </Card>
                    </div>
                </div>
            </PageShell>
        </DashboardLayout>
    );
}

export default function HelpPage() {
    return (
        <Suspense fallback={null}>
            <HelpInner />
        </Suspense>
    );
}
