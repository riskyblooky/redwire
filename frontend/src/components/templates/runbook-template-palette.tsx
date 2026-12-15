'use client';

/**
 * RunbookTemplatePalette — the runbook editor's test case template palette.
 *
 * Search plus a category filter, each template's workflow status, a preview
 * of its description / steps / expected result on hover or keyboard focus,
 * and adding either at the top level or under the tree node selected in the
 * editor (``targetLabel``).
 */

import { useMemo, useState } from 'react';
import { CheckCircle2, CornerDownRight, Plus, Search, X } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { TemplateStatusBadge } from '@/components/templates/template-status-badge';
import type { TestCaseTemplate } from '@/lib/hooks/use-testcase-templates';
import { cn } from '@/lib/utils';

const ALL = '__all__';

/** Templates matching the search text (title or category) and category. */
export function filterPaletteTemplates(templates: TestCaseTemplate[], search: string, category: string): TestCaseTemplate[] {
    const q = search.trim().toLowerCase();
    return templates.filter(t =>
        (category === ALL || t.category === category) &&
        (!q || t.title.toLowerCase().includes(q) || t.category.toLowerCase().includes(q)));
}

function excerpt(text: string | null | undefined, max = 280): string {
    const s = (text ?? '').trim();
    return s.length > max ? `${s.slice(0, max)}…` : s;
}

interface RunbookTemplatePaletteProps {
    templates: TestCaseTemplate[];
    isLoading: boolean;
    usedTemplateIds: Set<string>;
    /** Title of the tree node new templates go under (null: top level). */
    targetLabel: string | null;
    onClearTarget: () => void;
    onAdd: (template: TestCaseTemplate) => void;
}

export function RunbookTemplatePalette({
    templates, isLoading, usedTemplateIds, targetLabel, onClearTarget, onAdd,
}: RunbookTemplatePaletteProps) {
    const [search, setSearch] = useState('');
    const [category, setCategory] = useState(ALL);
    const categories = useMemo(() => [...new Set(templates.map(t => t.category))].sort(), [templates]);
    const filtered = useMemo(() => filterPaletteTemplates(templates, search, category), [templates, search, category]);

    return (
        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs sticky top-6">
            <CardHeader className="pb-3">
                <CardTitle className="text-white text-base">Template Palette</CardTitle>
                <CardDescription>
                    Click to add a template. Select a node in the tree to add under it.
                </CardDescription>
                <div className={cn('mt-2 flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-xs',
                    targetLabel ? 'border-primary/30 bg-primary/10 text-primary' : 'border-slate-800 text-muted-foreground')}>
                    <CornerDownRight className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate flex-1" aria-live="polite">
                        {targetLabel ? <>Adding under <strong>{targetLabel}</strong></> : 'Adding at the top level'}
                    </span>
                    {targetLabel && (
                        <Button aria-label="Add at the top level instead" variant="ghost" size="icon"
                            className="h-5 w-5 text-primary hover:text-white" onClick={onClearTarget}>
                            <X className="h-3 w-3" />
                        </Button>
                    )}
                </div>
                <div className="relative mt-2">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                    <Input placeholder="Search templates…" value={search} onChange={e => setSearch(e.target.value)}
                        aria-label="Search templates" className="pl-9 bg-slate-800/50 border-slate-700" />
                </div>
                {categories.length > 1 && (
                    <Select value={category} onValueChange={setCategory}>
                        <SelectTrigger className="mt-2 h-9 bg-slate-800/50 border-slate-700 text-sm" aria-label="Category">
                            <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                            <SelectItem value={ALL}>All categories</SelectItem>
                            {categories.map(c => <SelectItem key={c} value={c}>{c}</SelectItem>)}
                        </SelectContent>
                    </Select>
                )}
            </CardHeader>
            <CardContent className="max-h-[60vh] overflow-y-auto space-y-1">
                {isLoading ? (
                    <div className="flex items-center justify-center py-8">
                        <Spinner size="lg" className="text-primary" />
                    </div>
                ) : filtered.length === 0 ? (
                    <p className="text-sm text-slate-500 text-center py-4">No templates found</p>
                ) : (
                    <TooltipProvider delayDuration={350}>
                        {filtered.map(tmpl => {
                            const isUsed = usedTemplateIds.has(tmpl.id);
                            const preview = [
                                ['Description', excerpt(tmpl.description)],
                                ['Steps', excerpt(tmpl.steps)],
                                ['Expected result', excerpt(tmpl.expected_result, 160)],
                            ].filter(([, v]) => v);
                            return (
                                <Tooltip key={tmpl.id}>
                                    <TooltipTrigger asChild>
                                        <button
                                            onClick={() => !isUsed && onAdd(tmpl)}
                                            aria-disabled={isUsed}
                                            aria-label={isUsed ? `${tmpl.title} (already in the tree)` : `Add ${tmpl.title}${targetLabel ? ` under ${targetLabel}` : ''}`}
                                            className={cn('w-full text-left px-3 py-2.5 rounded-lg border transition-all group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60',
                                                isUsed ? 'border-emerald-500/20 bg-emerald-500/5 opacity-60 cursor-not-allowed'
                                                    : 'border-slate-800 hover:border-primary/30 hover:bg-primary/5')}
                                        >
                                            <div className="flex items-center justify-between">
                                                <span className={cn('text-sm font-medium truncate mr-2', isUsed ? 'text-slate-400' : 'text-white')}>{tmpl.title}</span>
                                                {isUsed
                                                    ? <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
                                                    : <Plus className="h-4 w-4 text-slate-600 group-hover:text-primary shrink-0 transition-colors" />}
                                            </div>
                                            <div className="mt-1 flex items-center gap-1.5">
                                                <Badge variant="outline" className={cn('text-[10px]', isUsed ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20' : 'bg-cyan-500/10 text-cyan-400 border-cyan-500/20')}>
                                                    {tmpl.category}
                                                </Badge>
                                                <TemplateStatusBadge status={tmpl.status} />
                                            </div>
                                        </button>
                                    </TooltipTrigger>
                                    <TooltipContent side="left" className="max-w-sm bg-slate-900 border-slate-700 text-left">
                                        <p className="text-xs font-semibold text-white">{tmpl.title}</p>
                                        {preview.length === 0 ? (
                                            <p className="text-[11px] text-slate-500 mt-1">No description.</p>
                                        ) : preview.map(([label, value]) => (
                                            <div key={label} className="mt-1.5">
                                                <p className="text-[10px] uppercase tracking-wider text-slate-500">{label}</p>
                                                <p className="text-[11px] text-slate-300 whitespace-pre-line">{value}</p>
                                            </div>
                                        ))}
                                    </TooltipContent>
                                </Tooltip>
                            );
                        })}
                    </TooltipProvider>
                )}
            </CardContent>
        </Card>
    );
}
