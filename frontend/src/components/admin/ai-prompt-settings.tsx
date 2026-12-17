'use client';

import { useEffect, useMemo, useState } from 'react';
import { FileText, RotateCcw, Save, Undo2, Braces, ChevronDown, ChevronRight, ShieldCheck } from 'lucide-react';
import { toast } from 'sonner';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { MarkdownEditor } from '@/components/ui/markdown-editor';
import { Skeleton } from '@/components/ui/skeleton';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { apiErrorMessage } from '@/lib/api';
import { useNavigationGuard } from '@/lib/hooks/use-navigation-guard';
import { useAiPrompts, useResetAiPrompt, useUpdateAiPrompt, type AiPrompt } from '@/lib/hooks/use-ai-prompts';
import { cn, timeAgo } from '@/lib/utils';
import { QueryError } from '@/components/ui/query-error';

/**
 * Admin → AI Assistant → Prompts: the instruction text behind Draft with AI
 * and the editor assistant bar, one prompt per field plus the shared rules.
 * Each can be overridden and reset to the shipped default. Placeholders are
 * a fixed list replaced on the server; the record's own content is always
 * added by the server after the prompt, never through a placeholder.
 */
export function AiPromptSettings({ canManage }: { canManage: boolean }) {
    const { data, isLoading, isError, error, refetch } = useAiPrompts();
    const update = useUpdateAiPrompt();
    const reset = useResetAiPrompt();
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const [selectedKey, setSelectedKey] = useState<string>('draft.rules');
    const [text, setText] = useState('');
    // TipTap re-serialises the markdown it loads (joins wrapped lines, spaces
    // list items), so a just-opened prompt never equals the stored string.
    // ``baseline`` is the editor's own rendering of the stored text, taken
    // when it mounts; only a change from that is an edit. ``loaded`` names the
    // prompt + stored text the editor was mounted with.
    const [baseline, setBaseline] = useState<string | null>(null);
    const [loaded, setLoaded] = useState<string | null>(null);
    const [showDefault, setShowDefault] = useState(false);

    const prompts = useMemo(() => data?.prompts ?? [], [data]);
    const selected = prompts.find(p => p.key === selectedKey) ?? prompts[0];
    const current = selected ? (selected.override ?? selected.default) : '';
    const loadKey = selected ? `${selected.key}\u0000${current}` : null;
    const isDirty = !!selected && loaded === loadKey && text !== current && text !== baseline;
    const maxLength = data?.max_length ?? 8192;

    useNavigationGuard(isDirty, confirm);

    // Load the selected prompt into the editor (and again after a save/reset
    // refetch changes what is stored).
    useEffect(() => { setText(current); setBaseline(null); setLoaded(loadKey); }, [selected?.key, current]); // eslint-disable-line react-hooks/exhaustive-deps

    const groups = useMemo(() => {
        const out: { name: string; items: AiPrompt[] }[] = [];
        for (const p of prompts) {
            const g = out.find(x => x.name === p.group);
            if (g) g.items.push(p); else out.push({ name: p.group, items: [p] });
        }
        return out;
    }, [prompts]);

    const select = async (key: string) => {
        if (key === selected?.key) return;
        if (isDirty) {
            const ok = await confirm({
                title: 'Discard unsaved changes?',
                description: `Your edits to "${selected?.label}" have not been saved.`,
                confirmLabel: 'Discard',
                variant: 'warning',
            });
            if (ok !== true) return;
        }
        setShowDefault(false);
        setSelectedKey(key);
    };

    const save = async () => {
        if (!selected) return;
        if (!text.trim()) {
            toast.error('A prompt can’t be blank. Use “Reset to default” to go back to the shipped text.');
            return;
        }
        try {
            // TipTap escapes square brackets (\[affected host\]); the prompts tell
            // the model to write [bracketed] gaps, so store them plain.
            await update.mutateAsync({ key: selected.key, text: text.replace(/\\([[\]])/g, '$1') });
            toast.success(`Saved the “${selected.label}” prompt`);
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Could not save the prompt'));
        }
    };

    const resetToDefault = async () => {
        if (!selected) return;
        const ok = await confirm({
            title: 'Reset to the default prompt?',
            description: `The custom text for "${selected.label}" is removed and the shipped default is used again.`,
            confirmLabel: 'Reset',
            variant: 'warning',
        });
        if (ok !== true) return;
        try {
            await reset.mutateAsync(selected.key);
            toast.success(`“${selected.label}” is back to the default`);
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Could not reset the prompt'));
        }
    };

    const customCount = prompts.filter(p => p.override !== null).length;

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader>
                <CardTitle className="text-white text-base flex items-center gap-2">
                    <FileText className="h-4 w-4 text-violet-400" />
                    Prompts
                    {customCount > 0 && (
                        <Badge variant="outline" className="ml-1 border-violet-500/40 text-violet-300 text-[10px]">
                            {customCount} customised
                        </Badge>
                    )}
                </CardTitle>
                <CardDescription>
                    The instructions behind <strong>Draft with AI</strong> and the editor&apos;s assistant bar: shared
                    rules, plus one prompt per field. A custom prompt replaces the shipped default for that field;
                    reset it to go back.
                </CardDescription>
            </CardHeader>
            <CardContent>
                {isError ? (
                    <QueryError title="Couldn't load the AI prompts" error={error} onRetry={() => { void refetch(); }} />
                ) : isLoading || !selected ? (
                    <Skeleton className="h-64 w-full" />
                ) : (
                    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
                        {/* Prompt list, grouped by record type */}
                        <nav aria-label="Prompts" className="max-h-[560px] overflow-y-auto rounded-md border border-slate-800 bg-slate-950/40 p-2">
                            {groups.map(g => (
                                <div key={g.name} className="mb-2 last:mb-0">
                                    <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">{g.name}</div>
                                    {g.items.map(p => (
                                        <button
                                            key={p.key}
                                            type="button"
                                            onClick={() => select(p.key)}
                                            aria-current={p.key === selected.key ? 'true' : undefined}
                                            className={cn(
                                                'flex w-full items-center justify-between gap-2 rounded px-2 py-1.5 text-left text-xs transition-colors',
                                                p.key === selected.key
                                                    ? 'bg-violet-500/15 text-violet-200'
                                                    : 'text-slate-300 hover:bg-accent hover:text-slate-100',
                                            )}
                                        >
                                            <span className="truncate">{p.label}</span>
                                            {p.override !== null && (
                                                <span className="shrink-0 rounded bg-violet-500/20 px-1.5 text-[10px] text-violet-300">custom</span>
                                            )}
                                        </button>
                                    ))}
                                </div>
                            ))}
                        </nav>

                        {/* Editor for the selected prompt */}
                        <div className="min-w-0 space-y-3">
                            <div>
                                <div className="flex flex-wrap items-center gap-2">
                                    <h3 className="text-sm font-semibold text-slate-100">{selected.group} / {selected.label}</h3>
                                    <code className="rounded bg-slate-800/60 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">{selected.key}</code>
                                    {selected.override !== null
                                        ? <Badge variant="outline" className="border-violet-500/40 text-violet-300 text-[10px]">Custom</Badge>
                                        : <Badge variant="outline" className="border-slate-700 text-slate-400 text-[10px]">Default</Badge>}
                                </div>
                                <p className="mt-1 text-xs text-muted-foreground">{selected.description}</p>
                                {selected.override !== null && selected.updated_at && (
                                    <p className="mt-0.5 text-[11px] text-slate-500">
                                        Customised {timeAgo(selected.updated_at)}{selected.updated_by_username ? ` by ${selected.updated_by_username}` : ''}
                                    </p>
                                )}
                            </div>

                            {/* TipTap edits it; what is stored and sent to the AI is the raw markdown. */}
                            {loaded === loadKey && (
                                <MarkdownEditor
                                    key={loadKey ?? ''}
                                    id="ai-prompt-editor"
                                    value={text}
                                    onChange={setText}
                                    onEditorReady={ed => setBaseline(prev => prev ?? (ed.storage.markdown?.getMarkdown?.() ?? null))}
                                    disabled={!canManage}
                                    minHeight="280px"
                                    placeholder="The prompt text (markdown)"
                                />
                            )}
                            <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className={cn('text-[11px]', text.length >= maxLength ? 'text-amber-400' : 'text-slate-500')}>
                                    {text.length.toLocaleString()} / {maxLength.toLocaleString()} characters
                                </span>
                                {canManage && (
                                    <div className="flex flex-wrap items-center gap-2">
                                        {isDirty && (
                                            <Button variant="ghost" size="sm" onClick={() => setText(current)}>
                                                <Undo2 className="mr-1.5 h-3.5 w-3.5" /> Discard
                                            </Button>
                                        )}
                                        {selected.override !== null && (
                                            <Button variant="outline" size="sm" onClick={resetToDefault} disabled={reset.isPending}>
                                                <RotateCcw className="mr-1.5 h-3.5 w-3.5" /> Reset to default
                                            </Button>
                                        )}
                                        <Button size="sm" onClick={save} disabled={!isDirty || update.isPending}>
                                            <Save className="mr-1.5 h-3.5 w-3.5" /> Save
                                        </Button>
                                    </div>
                                )}
                            </div>

                            {/* The shipped default, for reference while customised */}
                            {selected.override !== null && (
                                <div className="rounded-md border border-slate-800 bg-slate-950/30">
                                    <button
                                        type="button"
                                        onClick={() => setShowDefault(v => !v)}
                                        className="flex w-full items-center gap-1.5 px-3 py-2 text-left text-xs text-slate-400 hover:text-slate-200"
                                    >
                                        {showDefault ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                                        Shipped default
                                    </button>
                                    {showDefault && (
                                        <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words border-t border-slate-800 px-3 py-2 font-mono text-[11px] text-slate-400">
                                            {selected.default}
                                        </pre>
                                    )}
                                </div>
                            )}

                            {/* Placeholders */}
                            <div className="rounded-md border border-slate-800 bg-slate-950/30 p-3">
                                <div className="mb-2 flex items-center gap-1.5 text-xs font-medium text-slate-300">
                                    <Braces className="h-3.5 w-3.5 text-violet-400" /> Placeholders
                                </div>
                                <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 text-[11px] sm:grid-cols-[auto_minmax(0,1fr)]">
                                    {data?.placeholders.map(ph => (
                                        <div key={ph.name} className="contents">
                                            <dt><code className="font-mono text-violet-300">{`{${ph.name}}`}</code></dt>
                                            <dd className="text-slate-400">{ph.description}</dd>
                                        </div>
                                    ))}
                                </dl>
                                <p className="mt-2 flex items-start gap-1.5 text-[11px] text-slate-500">
                                    <ShieldCheck className="mt-px h-3.5 w-3.5 shrink-0 text-emerald-400" />
                                    Only these names are replaced; any other text in braces is sent as written. The record&apos;s
                                    own content (title, other fields, current text, house-style examples) is always added by the
                                    server after your prompt, marked as untrusted data, so it never needs a placeholder.
                                </p>
                            </div>
                        </div>
                    </div>
                )}
                <ConfirmDialog />
            </CardContent>
        </Card>
    );
}
