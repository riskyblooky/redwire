'use client';

import { useEffect, useRef, useState } from 'react';
import { ChevronRight, ScrollText } from 'lucide-react';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { useChangelog, type ChangelogEntry } from '@/lib/hooks/use-changelog';
import { useUiPreferences, useUpdateUiPreferences } from '@/lib/hooks/use-ui-preferences';
import { EXPANDED_RELEASES, compareVersions, countNewSince, latestVersion } from '@/lib/changelog-seen';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { MarkdownPreview } from '@/components/ui/markdown-editor';
import { PageLoader } from '@/components/ui/spinner';
import { cn } from '@/lib/utils';
import { QueryError } from '@/components/ui/query-error';

function Divider({ label, accent }: { label: string; accent?: boolean }) {
    return (
        <div className="flex items-center gap-3 py-1" role="separator" aria-label={label}>
            <div className={cn('h-px flex-1', accent ? 'bg-primary/50' : 'bg-slate-800')} />
            <span className={cn('text-xs font-medium uppercase tracking-wider', accent ? 'text-primary' : 'text-slate-500')}>{label}</span>
            <div className={cn('h-px flex-1', accent ? 'bg-primary/50' : 'bg-slate-800')} />
        </div>
    );
}

function Release({ entry, current, isNew, open, onToggle }: {
    entry: ChangelogEntry;
    current: boolean;
    isNew: boolean;
    open: boolean;
    onToggle: () => void;
}) {
    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardContent className="p-0">
                <button
                    type="button"
                    onClick={onToggle}
                    aria-expanded={open}
                    className="flex w-full items-baseline gap-2 rounded-lg px-4 py-3 text-left hover:bg-slate-800/40"
                >
                    <ChevronRight className={cn('h-4 w-4 shrink-0 self-center text-slate-500 transition-transform', open && 'rotate-90')} />
                    <h2 className="text-lg font-semibold text-white">v{entry.version}</h2>
                    <span className="text-xs text-slate-500">{entry.date}</span>
                    {current && (
                        <Badge className="border-emerald-500/30 bg-emerald-500/15 text-[10px] text-emerald-400">current</Badge>
                    )}
                    {isNew && (
                        <Badge className="border-primary/30 bg-primary/15 text-[10px] text-primary">new</Badge>
                    )}
                </button>
                {open && (
                    <div className="px-4 pb-4">
                        <MarkdownPreview value={entry.body} />
                    </div>
                )}
            </CardContent>
        </Card>
    );
}

export default function ChangelogPage() {
    const { data, isLoading, isError, error, refetch } = useChangelog();
    const { data: prefs } = useUiPreferences();
    const updatePrefs = useUpdateUiPreferences();

    // The last-seen release as it was when the page opened: captured before
    // this visit marks the newest one seen, so the divider survives the write.
    const [baseline, setBaseline] = useState<string | null | undefined>(undefined);
    const marked = useRef(false);
    // Releases the user toggled away from their default (expanded / collapsed).
    const [toggled, setToggled] = useState<Set<string>>(() => new Set());

    const entries = data?.entries ?? [];
    const latest = data ? latestVersion(data.current_version, data.entries) : null;

    useEffect(() => {
        if (prefs && baseline === undefined) setBaseline(prefs.changelog_seen_version);
    }, [prefs, baseline]);

    useEffect(() => {
        if (baseline === undefined || !latest || marked.current) return;
        marked.current = true;
        if (!baseline || compareVersions(latest, baseline) > 0) {
            updatePrefs.mutate({ changelog_seen_version: latest });
        }
    }, [baseline, latest, updatePrefs]);

    const newCount = countNewSince(entries, baseline);
    const expandedByDefault = Math.max(EXPANDED_RELEASES, newCount);
    const isOpen = (i: number, version: string) => (i < expandedByDefault) !== toggled.has(version);
    const toggle = (version: string) => setToggled((prev) => {
        const next = new Set(prev);
        if (next.has(version)) next.delete(version); else next.add(version);
        return next;
    });
    const allOpen = entries.every((e, i) => isOpen(i, e.version));
    const setAll = (open: boolean) => setToggled(new Set(
        entries.filter((e, i) => (i < expandedByDefault) !== open).map((e) => e.version),
    ));

    return (
        <DashboardLayout>
            <PageShell width="prose">
                <PageHeader
                    icon={ScrollText}
                    title="Changelog"
                    subtitle={data?.current_version ? `Currently running v${data.current_version}` : undefined}
                    actions={entries.length > expandedByDefault ? (
                        <Button variant="outline" size="sm" className="border-slate-700" onClick={() => setAll(!allOpen)}>
                            {allOpen ? 'Collapse older' : 'Expand all'}
                        </Button>
                    ) : undefined}
                />

                {isError ? (
                    <QueryError title="Couldn't load the release notes" error={error} onRetry={() => { void refetch(); }} />
                ) : isLoading ? (
                    <PageLoader className="py-16" />
                ) : entries.length === 0 ? (
                    <Card className="border-slate-800 bg-slate-900/50">
                        <CardContent className="py-16 text-center text-slate-500">No release notes yet.</CardContent>
                    </Card>
                ) : (
                    <div className="space-y-3">
                        {newCount > 0 && (
                            <Divider accent label={`New since your last visit (v${baseline})`} />
                        )}
                        {entries.map((e, i) => (
                            <div key={e.version} className="space-y-3">
                                {newCount > 0 && i === newCount && <Divider label="Earlier releases" />}
                                <Release
                                    entry={e}
                                    current={e.version === data?.current_version}
                                    isNew={i < newCount}
                                    open={isOpen(i, e.version)}
                                    onToggle={() => toggle(e.version)}
                                />
                            </div>
                        ))}
                    </div>
                )}
            </PageShell>
        </DashboardLayout>
    );
}
