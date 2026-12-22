'use client';

/**
 * Template variables in the finding / test case template editors:
 * an Insert variable menu (into the field last focused), a warning listing
 * unknown variables in the text, and "Preview with engagement…", which
 * resolves the current text against an engagement the user can see (the
 * backend does the substitution; see use-template-variables.ts).
 */
import { Fragment, useRef, useState } from 'react';
import type { Editor } from '@tiptap/react';
import { Braces, Eye, AlertTriangle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
    DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Label } from '@/components/ui/label';
import { Spinner } from '@/components/ui/spinner';
import { useEngagements } from '@/lib/hooks/use-engagements';
import {
    TEMPLATE_TOKEN, tokenName, unknownTokens, useResolveTemplateVariables, useTemplateVariables,
    type TemplateTextFields, type TemplateVariablesResolution,
} from '@/lib/hooks/use-template-variables';
import { apiErrorMessage } from '@/lib/api';
import { cn, pluralize } from '@/lib/utils';

type FieldKey = keyof TemplateTextFields;

/**
 * Where "Insert variable" puts the token: the field last focused (a markdown
 * editor at its cursor, or a plain input at its selection); `fallback` until
 * one is focused.
 */
export function useVariableInsertion(fallback: FieldKey) {
    const editors = useRef(new Map<FieldKey, Editor>());
    const inputs = useRef(new Map<FieldKey, { el: HTMLInputElement | null; value: string; set: (v: string) => void }>());
    const last = useRef<FieldKey>(fallback);

    /** Spread on a MarkdownEditor. */
    const editorProps = (key: FieldKey) => ({
        onEditorReady: (ed: Editor) => {
            if (editors.current.get(key) === ed) return;
            editors.current.set(key, ed);
            ed.on('focus', () => { last.current = key; });
        },
    });

    /** Spread on a plain <Input> (its value and setter, for inserting). */
    const inputProps = (key: FieldKey, value: string, set: (v: string) => void) => {
        const prev = inputs.current.get(key);
        inputs.current.set(key, { el: prev?.el ?? null, value, set });
        return {
            ref: (el: HTMLInputElement | null) => {
                const cur = inputs.current.get(key);
                if (cur) cur.el = el;
            },
            onFocus: () => { last.current = key; },
        };
    };

    const insert = (token: string) => {
        const key = last.current;
        const input = inputs.current.get(key);
        if (input) {
            const el = input.el;
            const start = el?.selectionStart ?? input.value.length;
            const end = el?.selectionEnd ?? start;
            input.set(input.value.slice(0, start) + token + input.value.slice(end));
            requestAnimationFrame(() => {
                el?.focus();
                el?.setSelectionRange(start + token.length, start + token.length);
            });
            return;
        }
        const ed = editors.current.get(key) ?? editors.current.get(fallback);
        ed?.chain().focus().insertContent(token).run();
    };

    return { editorProps, inputProps, insert };
}

/** Text with its `{{ … }}` tokens marked: unknown ones in red, known ones in the accent. */
export function HighlightedTemplateText({ text, known }: { text: string; known: Set<string> }) {
    const parts: React.ReactNode[] = [];
    let at = 0;
    for (const m of text.matchAll(TEMPLATE_TOKEN)) {
        const i = m.index ?? 0;
        if (i > at) parts.push(text.slice(at, i));
        const isKnown = known.has(tokenName(m[1]));
        parts.push(
            <mark
                key={i}
                title={isKnown ? 'No value for this engagement: left as written' : 'Unknown variable: left as written'}
                className={cn('rounded px-0.5 font-mono text-[0.85em]',
                    isKnown ? 'bg-primary/15 text-primary' : 'bg-red-500/15 text-red-400 ring-1 ring-red-500/40')}
            >
                {m[0]}
            </mark>,
        );
        at = i + m[0].length;
    }
    if (at < text.length) parts.push(text.slice(at));
    return <>{parts.map((p, i) => <Fragment key={i}>{p}</Fragment>)}</>;
}

const FIELD_LABELS: Record<FieldKey, string> = {
    title: 'Title', description: 'Description', impact: 'Impact', mitigations: 'Mitigations', fix_verification: 'How to confirm the fix',
    references: 'References', steps: 'Steps', expected_result: 'Expected result',
};

function PreviewDialog({ open, onOpenChange, fields, known }: {
    open: boolean; onOpenChange: (o: boolean) => void; fields: TemplateTextFields; known: Set<string>;
}) {
    const { data: engagements = [], isLoading } = useEngagements();
    const [engagementId, setEngagementId] = useState('');
    const [result, setResult] = useState<TemplateVariablesResolution | null>(null);
    const [error, setError] = useState<string | null>(null);
    const resolve = useResolveTemplateVariables();

    const run = async (id: string) => {
        setEngagementId(id);
        setError(null);
        try {
            setResult(await resolve.mutateAsync({ engagementId: id, fields }));
        } catch (err) {
            setResult(null);
            setError(apiErrorMessage(err, 'Could not resolve the variables'));
        }
    };

    const shown = (Object.keys(FIELD_LABELS) as FieldKey[]).filter(k => fields[k]);
    return (
        <Dialog open={open} onOpenChange={(o) => { onOpenChange(o); if (!o) { setResult(null); setEngagementId(''); } }}>
            <DialogContent className="max-w-3xl max-h-[85vh] overflow-y-auto bg-slate-900 border-slate-800">
                <DialogHeader>
                    <DialogTitle>Preview with engagement</DialogTitle>
                    <DialogDescription>
                        The template text with its variables filled in from an engagement, as a finding or test
                        case made from it would get them. Nothing is saved.
                    </DialogDescription>
                </DialogHeader>
                <div className="space-y-2">
                    <Label htmlFor="tplvar-engagement">Engagement</Label>
                    <Select value={engagementId} onValueChange={run}>
                        <SelectTrigger id="tplvar-engagement" className="bg-slate-800/50 border-slate-700">
                            <SelectValue placeholder={isLoading ? 'Loading…' : 'Pick an engagement…'} />
                        </SelectTrigger>
                        <SelectContent className="bg-slate-900 border-slate-800">
                            {engagements.map(e => <SelectItem key={e.id} value={e.id}>{e.name}</SelectItem>)}
                        </SelectContent>
                    </Select>
                    <p className="text-xs text-muted-foreground">
                        Asset variables have no value here: they fill in from the assets picked on the finding.
                    </p>
                </div>
                {resolve.isPending && <div className="flex justify-center py-6"><Spinner /></div>}
                {error && <p className="text-sm text-red-400">{error}</p>}
                {result && !resolve.isPending && (
                    <div className="space-y-4" data-testid="template-variables-preview">
                        {(result.unknown.length > 0 || result.unavailable.length > 0) && (
                            <div className="rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-300 space-y-1">
                                {result.unknown.length > 0 && (
                                    <p>Unknown, left as written: {result.unknown.map(n => `{{ ${n} }}`).join(', ')}</p>
                                )}
                                {result.unavailable.length > 0 && (
                                    <p>No value for this engagement, left as written: {result.unavailable.map(n => `{{ ${n} }}`).join(', ')}</p>
                                )}
                            </div>
                        )}
                        {shown.map(k => (
                            <div key={k} className="space-y-1">
                                <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{FIELD_LABELS[k]}</div>
                                <div className="whitespace-pre-wrap break-words rounded-md border border-slate-800 bg-slate-950/50 p-3 text-sm text-slate-200">
                                    <HighlightedTemplateText text={result.fields[k] ?? ''} known={known} />
                                </div>
                            </div>
                        ))}
                        <p className="text-xs text-muted-foreground">Rich fields are shown as their markdown source.</p>
                    </div>
                )}
            </DialogContent>
        </Dialog>
    );
}

/**
 * The variables bar of a template editor: Insert variable, Preview with
 * engagement…, and the unknown variables in the current text.
 */
export function TemplateVariablesBar({ fields, onInsert }: {
    fields: TemplateTextFields;
    onInsert: (token: string) => void;
}) {
    const { data: variables = [] } = useTemplateVariables();
    const [previewOpen, setPreviewOpen] = useState(false);
    const known = new Set(variables.map(v => v.name));
    const unknown = variables.length ? unknownTokens(Object.values(fields), known) : [];
    const groups = [...new Set(variables.map(v => v.group))];

    return (
        <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
                <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                        <Button variant="outline" size="sm" className="gap-2 border-slate-700" disabled={!variables.length}>
                            <Braces className="h-4 w-4" /> Insert variable
                        </Button>
                    </DropdownMenuTrigger>
                    {/* Focus stays in the field the variable went into (not back on the button). */}
                    <DropdownMenuContent align="start" onCloseAutoFocus={(e) => e.preventDefault()}
                        className="w-96 max-h-[min(60vh,var(--radix-dropdown-menu-content-available-height))] overflow-y-auto bg-slate-900 border-slate-800">
                        {groups.map((g, gi) => (
                            <Fragment key={g}>
                                {gi > 0 && <DropdownMenuSeparator />}
                                <DropdownMenuLabel className="text-xs text-muted-foreground">{g}</DropdownMenuLabel>
                                {variables.filter(v => v.group === g).map(v => (
                                    <DropdownMenuItem key={v.name} onSelect={() => onInsert(`{{ ${v.name} }}`)}
                                        className="flex flex-col items-start gap-0.5">
                                        <span className="font-mono text-xs text-primary">{`{{ ${v.name} }}`}</span>
                                        <span className="text-xs text-muted-foreground">{v.description} e.g. {v.example}</span>
                                    </DropdownMenuItem>
                                ))}
                            </Fragment>
                        ))}
                    </DropdownMenuContent>
                </DropdownMenu>
                <Button variant="outline" size="sm" className="gap-2 border-slate-700" onClick={() => setPreviewOpen(true)}>
                    <Eye className="h-4 w-4" /> Preview with engagement…
                </Button>
                <span className="text-xs text-muted-foreground">
                    Variables fill in from the engagement when the template is used.
                </span>
            </div>
            {unknown.length > 0 && (
                <p className="flex items-start gap-1.5 text-xs text-red-400" data-testid="template-variables-unknown">
                    <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
                    <span>
                        Unknown {pluralize(unknown.length, 'variable')}, left as written when the template is used:{' '}
                        {unknown.map((n, i) => (
                            <Fragment key={n}>{i > 0 && ', '}<mark className="rounded bg-red-500/15 px-0.5 font-mono text-red-400">{`{{ ${n} }}`}</mark></Fragment>
                        ))}
                    </span>
                </p>
            )}
            <PreviewDialog open={previewOpen} onOpenChange={setPreviewOpen} fields={fields} known={known} />
        </div>
    );
}
