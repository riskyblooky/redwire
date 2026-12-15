'use client';

/**
 * TemplateAttackCoverage — the template library's ATT&CK coverage: which
 * Enterprise techniques have a test case or finding template, and which
 * have none, by tactic. Counts only the templates the viewer can see (the
 * server applies each library's visibility). A base technique counts as
 * covered when it or one of its sub-techniques is. Clicking a technique
 * lists the templates covering it.
 */

import { useMemo, useState } from 'react';
import Link from 'next/link';
import { ClipboardList, ExternalLink, FileText, Search, X } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { PageLoader } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import { TemplateStatusBadge } from '@/components/templates/template-status-badge';
import {
    TACTICS, TACTIC_MAP, TECHNIQUE_MAP, getBaseTechniquesByTactic, getSubTechniques,
} from '@/lib/attack-data';
import {
    useTemplateAttackCoverage, type CoverageTemplateRef, type TechniqueTemplates,
} from '@/lib/hooks/use-template-coverage';
import { cn, pluralize } from '@/lib/utils';
import { rollupCount, templatesFor, type CoverageSource } from '@/lib/template-coverage';

type Show = 'all' | 'covered' | 'gaps';

export function TemplateAttackCoverage() {
    const { data, isLoading, isError, error, refetch } = useTemplateAttackCoverage();
    const [source, setSource] = useState<CoverageSource>('both');
    const [show, setShow] = useState<Show>('all');
    const [search, setSearch] = useState('');
    const [selected, setSelected] = useState<string | null>(null);
    const techniques = useMemo(() => data?.techniques ?? {}, [data]);
    const q = search.trim().toLowerCase();

    const columns = useMemo(() => TACTICS.map(tactic => {
        const all = getBaseTechniquesByTactic(tactic.id).map(t => ({ tech: t, count: rollupCount(techniques, t, source) }));
        const covered = all.filter(c => c.count > 0).length;
        const visible = all.filter(({ tech, count }) =>
            (show === 'all' || (show === 'covered' ? count > 0 : count === 0)) &&
            (!q || tech.id.toLowerCase().includes(q) || tech.name.toLowerCase().includes(q)));
        return { tactic, total: all.length, covered, visible };
    }), [techniques, source, show, q]);

    const totals = useMemo(() => {
        const seen = new Map<string, boolean>();
        for (const col of columns) {
            for (const t of getBaseTechniquesByTactic(col.tactic.id)) {
                if (!seen.has(t.id)) seen.set(t.id, rollupCount(techniques, t, source) > 0);
            }
        }
        const covered = [...seen.values()].filter(Boolean).length;
        return { covered, total: seen.size };
    }, [columns, techniques, source]);

    if (isLoading) return <PageLoader size="lg" className="py-12" />;
    if (isError) return <QueryError error={error} onRetry={() => refetch()} />;
    if (!data) return null;

    const pct = totals.total ? Math.round((totals.covered / totals.total) * 100) : 0;

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader>
                <CardTitle className="text-white">ATT&amp;CK Coverage</CardTitle>
                <CardDescription>
                    Which techniques have a test case or finding template, from the templates you can see.
                    A technique counts as covered when it or one of its sub-techniques is.
                </CardDescription>
                <div className="mt-3 flex flex-wrap items-center gap-3 text-xs">
                    <Badge variant="outline" className="border-primary/30 text-primary bg-primary/10">
                        {totals.covered} of {totals.total} techniques covered ({pct}%)
                    </Badge>
                    <span className="text-muted-foreground">
                        Test case templates mapped: {data.testcase_templates_mapped} of {data.testcase_templates_total}
                    </span>
                    <span className="text-muted-foreground">
                        Finding templates mapped: {data.finding_templates_mapped} of {data.finding_templates_total}
                    </span>
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                    <Segmented label="Templates" value={source} onChange={setSource} options={[
                        ['both', 'All templates'], ['testcase', 'Test case'], ['finding', 'Finding'],
                    ]} />
                    <Segmented label="Show" value={show} onChange={setShow} options={[
                        ['all', 'All'], ['covered', 'Covered'], ['gaps', 'Gaps'],
                    ]} />
                    <div className="relative w-56">
                        <Search className="absolute left-2 top-2 h-4 w-4 text-slate-500" />
                        <Input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search techniques…"
                            aria-label="Search techniques" className="pl-8 h-8 text-xs bg-slate-900/50 border-slate-700" />
                    </div>
                </div>
            </CardHeader>
            <CardContent className="space-y-4">
                <div className="rounded-lg border border-slate-800/60 bg-slate-950/30 max-h-[calc(100vh-360px)] overflow-auto">
                    <div className="flex gap-1.5 min-w-[1200px] p-2">
                        {columns.map(({ tactic, total, covered, visible }) => (
                            <div key={tactic.id} className="flex-1 min-w-[140px]">
                                <div className="sticky top-0 z-10 bg-primary/20 backdrop-blur-sm border border-primary/30 rounded-t-lg p-2 mb-1">
                                    <h3 className="text-[10px] font-bold uppercase tracking-wider text-primary text-center leading-tight">{tactic.name}</h3>
                                    <p className="text-[9px] text-primary/70 text-center mt-0.5">{covered}/{total}</p>
                                </div>
                                <div className="space-y-0.5">
                                    {visible.map(({ tech, count }) => (
                                        <button key={tech.id} type="button"
                                            onClick={() => setSelected(selected === tech.id ? null : tech.id)}
                                            aria-pressed={selected === tech.id}
                                            aria-label={`${tech.id} ${tech.name}: ${count ? `${count} ${pluralize(count, 'template')}` : 'no templates'}`}
                                            className={cn('w-full text-left rounded border px-2 py-1 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60',
                                                count > 0 ? 'bg-emerald-500/15 border-emerald-500/30 hover:bg-emerald-500/25'
                                                    : 'bg-slate-900/30 border-slate-800/40 hover:bg-slate-800/50',
                                                selected === tech.id && 'ring-1 ring-primary/60')}>
                                            <div className="flex items-center gap-1">
                                                <span className={cn('font-mono text-[9px]', count > 0 ? 'text-emerald-300' : 'text-slate-500')}>{tech.id}</span>
                                                {count > 0 && <span className="ml-auto text-[9px] font-bold text-emerald-300">{count}</span>}
                                            </div>
                                            <p className={cn('truncate text-[9px]', count > 0 ? 'text-slate-200' : 'text-slate-500')}>{tech.name}</p>
                                        </button>
                                    ))}
                                    {visible.length === 0 && <p className="text-[10px] text-slate-600 text-center py-2">None</p>}
                                </div>
                            </div>
                        ))}
                    </div>
                </div>
                <div className="flex items-center gap-4 px-1 text-[10px] text-muted-foreground">
                    <span className="flex items-center gap-1.5"><span className="w-3 h-3 rounded border bg-emerald-500/15 border-emerald-500/30" />Has a template</span>
                    <span className="flex items-center gap-1.5"><span className="w-3 h-3 rounded border bg-slate-900/30 border-slate-800/40" />No template</span>
                </div>
                {selected && (
                    <TechniqueTemplatesPanel techniqueId={selected} techniques={techniques} source={source}
                        onClose={() => setSelected(null)} />
                )}
            </CardContent>
        </Card>
    );
}

function Segmented<T extends string>({ label, value, onChange, options }: {
    label: string; value: T; onChange: (v: T) => void; options: [T, string][];
}) {
    return (
        <div role="group" aria-label={label} className="flex rounded-md border border-slate-700 overflow-hidden">
            {options.map(([v, text]) => (
                <button key={v} type="button" onClick={() => onChange(v)} aria-pressed={value === v}
                    className={cn('px-2.5 h-8 text-xs transition-colors',
                        value === v ? 'bg-primary/20 text-primary' : 'text-slate-400 hover:text-white hover:bg-slate-800')}>
                    {text}
                </button>
            ))}
        </div>
    );
}

function TechniqueTemplatesPanel({ techniqueId, techniques, source, onClose }: {
    techniqueId: string;
    techniques: Record<string, TechniqueTemplates>;
    source: CoverageSource;
    onClose: () => void;
}) {
    const tech = TECHNIQUE_MAP.get(techniqueId);
    // The technique and its sub-techniques, each with the templates on it.
    const rows = [techniqueId, ...getSubTechniques(techniqueId).map(s => s.id)]
        .map(id => ({ id, entry: techniques[id] }))
        .filter(r => templatesFor(r.entry, source) > 0);
    return (
        <div className="rounded-lg border border-slate-800 bg-slate-950/40 p-4">
            <div className="flex items-start gap-2">
                <div className="flex-1 min-w-0">
                    <p className="text-sm font-semibold text-white">{techniqueId} — {tech?.name ?? techniqueId}</p>
                    {tech && (
                        <p className="text-[11px] text-muted-foreground">
                            {tech.tacticIds.map(id => TACTIC_MAP.get(id)?.name).filter(Boolean).join(', ')}
                            {' · '}
                            <a href={tech.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-0.5 hover:text-primary">
                                MITRE <ExternalLink className="h-3 w-3" />
                            </a>
                        </p>
                    )}
                </div>
                <Button aria-label="Close" variant="ghost" size="icon" className="h-7 w-7 text-slate-400" onClick={onClose}>
                    <X className="h-4 w-4" />
                </Button>
            </div>
            {rows.length === 0 ? (
                <p className="text-xs text-muted-foreground mt-3">No template covers this technique yet.</p>
            ) : rows.map(({ id, entry }) => (
                <div key={id} className="mt-3">
                    {id !== techniqueId && (
                        <p className="text-[11px] font-medium text-slate-300 mb-1">{id} — {TECHNIQUE_MAP.get(id)?.name ?? id}</p>
                    )}
                    <ul className="space-y-1">
                        {source !== 'finding' && entry!.testcase_templates.map(t => (
                            <TemplateRow key={`tc-${t.id}`} t={t} kind="testcase" />
                        ))}
                        {source !== 'testcase' && entry!.finding_templates.map(t => (
                            <TemplateRow key={`ft-${t.id}`} t={t} kind="finding" />
                        ))}
                    </ul>
                </div>
            ))}
        </div>
    );
}

function TemplateRow({ t, kind }: { t: CoverageTemplateRef; kind: 'testcase' | 'finding' }) {
    // The library tab, searched for this template (its list's URL state).
    const href = kind === 'testcase'
        ? `/templates?tab=testcases&tc_q=${encodeURIComponent(t.title)}`
        : `/templates?tab=findings&ft_q=${encodeURIComponent(t.title)}`;
    const Icon = kind === 'testcase' ? ClipboardList : FileText;
    return (
        <li className="flex items-center gap-2 text-xs">
            <Icon className="h-3.5 w-3.5 text-muted-foreground shrink-0" aria-hidden />
            <span className="sr-only">{kind === 'testcase' ? 'Test case template' : 'Finding template'}:</span>
            <Link href={href} className="text-slate-200 hover:text-primary hover:underline truncate">{t.title}</Link>
            {t.category && <span className="text-muted-foreground truncate">{t.category}</span>}
            <TemplateStatusBadge status={t.status} className="ml-auto" />
        </li>
    );
}
