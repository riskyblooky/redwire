'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Sparkles, Square, Wand2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Textarea } from '@/components/ui/textarea';
import { Spinner } from '@/components/ui/spinner';
import { ChatMarkdown, ChatMarkdownStyles } from '@/components/ui/chat-markdown';
import { streamAiChat } from '@/lib/ai-chat-stream';
import {
    cleanDraftOutput, draftApplyModes, draftButtonLabel, draftRequestBody, isBlankField,
    type DraftApplyMode,
} from '@/lib/ai-draft';
import { apiErrorMessage } from '@/lib/api';
import { useAiStatus } from '@/lib/hooks/use-ai';
import type { AiDraftTarget } from '@/lib/types';
import { cn } from '@/lib/utils';

const APPLY_LABEL: Record<DraftApplyMode, string> = { insert: 'Insert', replace: 'Replace', append: 'Append' };

interface AiDraftButtonProps {
    target: AiDraftTarget;
    /** The field's text right now; read when the dialog opens (redraft
     *  source) and when the draft is applied. */
    getCurrentText: () => string;
    /** Whether the field is empty, for the label ("Draft with AI" vs
     *  "Redraft"). Defaults to checking getCurrentText() at render. */
    empty?: boolean;
    /** Put the accepted draft into the field. The field's own save path
     *  stores it; nothing is saved here. */
    onApply: (draft: string, mode: DraftApplyMode) => void;
    /** Shown in the dialog title, e.g. "Impact". */
    fieldLabel?: string;
    disabled?: boolean;
    className?: string;
}

/**
 * Draft with AI: a small button that opens a dialog with an optional
 * instruction, streams a draft of one field from POST /ai/draft into a
 * read-only preview, and hands the accepted text to `onApply` (Insert for
 * an empty field, Replace or Append for a filled one). Renders nothing
 * unless the admin has AI on.
 */
export function AiDraftButton({ target, getCurrentText, empty, onApply, fieldLabel, disabled, className }: AiDraftButtonProps) {
    const { data: aiStatus } = useAiStatus();
    const [open, setOpen] = useState(false);
    const [instruction, setInstruction] = useState('');
    const [draft, setDraft] = useState('');
    const [streaming, setStreaming] = useState(false);
    // The field text when the dialog opened: what a redraft works from and
    // what decides Insert vs Replace/Append.
    const [source, setSource] = useState('');
    const abortRef = useRef<AbortController | null>(null);

    useEffect(() => () => abortRef.current?.abort(), []);

    const stop = useCallback(() => {
        abortRef.current?.abort();
        abortRef.current = null;
        setStreaming(false);
    }, []);

    const generate = useCallback(async () => {
        if (streaming) return;
        const ctrl = new AbortController();
        abortRef.current = ctrl;
        setDraft('');
        setStreaming(true);
        let raw = '';
        let failed = false;
        try {
            await streamAiChat(draftRequestBody(target, { instruction, currentText: source }), {
                path: '/ai/draft',
                signal: ctrl.signal,
                onEvent: (event, data) => {
                    if (event !== 'chunk' || failed) return;
                    if (data.error) {
                        failed = true;
                        toast.error('Draft failed', { description: data.error });
                        return;
                    }
                    raw += data.choices?.[0]?.delta?.content || '';
                    setDraft(cleanDraftOutput(raw));
                },
            });
        } catch (err) {
            if (!ctrl.signal.aborted) toast.error('Draft failed', { description: apiErrorMessage(err) });
        } finally {
            if (abortRef.current === ctrl) abortRef.current = null;
            setStreaming(false);
        }
    }, [streaming, target, instruction, source]);

    const openDialog = () => {
        setSource(getCurrentText() || '');
        setDraft('');
        setOpen(true);
    };

    const close = () => {
        stop();
        setOpen(false);
    };

    const apply = (mode: DraftApplyMode) => {
        const text = cleanDraftOutput(draft);
        if (!text) return;
        onApply(text, mode);
        toast.success(mode === 'append' ? 'Draft appended' : 'Draft inserted', {
            description: 'Review it, then save the field as usual.',
        });
        setOpen(false);
    };

    if (!aiStatus?.enabled) return null;

    const label = draftButtonLabel(empty ?? isBlankField(getCurrentText()));
    const modes = draftApplyModes(source);
    const ready = !!draft.trim() && !streaming;
    const pretty = fieldLabel?.replace(/_/g, ' ').toLowerCase();
    const title = pretty ? `${isBlankField(source) ? 'Draft' : 'Redraft'} ${pretty}` : label;

    return (
        <>
            <button
                type="button"
                onClick={openDialog}
                disabled={disabled}
                title={label === 'Redraft' ? 'Rewrite this field with AI, keeping its facts' : 'Draft this field from the record with AI'}
                className={cn(
                    'inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-primary hover:bg-primary/10 transition-colors disabled:opacity-40 disabled:pointer-events-none',
                    className,
                )}
            >
                <Wand2 className="h-3 w-3" /> {label}
            </button>
            <Dialog open={open} onOpenChange={(o) => { if (!o) close(); }}>
                <DialogContent
                    className="max-w-2xl bg-card border-border"
                    // Keep keys inside the dialog: an inline field's editor
                    // underneath reads Esc as cancel and Ctrl+Enter as save.
                    onKeyDown={(e) => e.stopPropagation()}
                >
                    <DialogHeader>
                        <DialogTitle className="flex items-center gap-2 text-foreground">
                            <Sparkles className="h-4 w-4 text-primary" /> {title}
                        </DialogTitle>
                        <DialogDescription className="text-muted-foreground">
                            {isBlankField(source)
                                ? 'Writes a first draft from this record’s other fields. Gaps are left as [bracketed] placeholders.'
                                : 'Rewrites the current text, keeping its facts.'}{' '}
                            Nothing is saved until you insert it and save the field.
                        </DialogDescription>
                    </DialogHeader>

                    <div className="space-y-1.5">
                        <Textarea
                            value={instruction}
                            onChange={(e) => setInstruction(e.target.value)}
                            onKeyDown={(e) => {
                                if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); generate(); }
                            }}
                            placeholder="Optional instruction: what to focus on, tone, length… (⌘/Ctrl+Enter to generate)"
                            maxLength={2000}
                            rows={2}
                            disabled={streaming}
                            className="bg-background border-input text-sm text-foreground resize-none"
                        />
                    </div>

                    <div
                        aria-live="polite"
                        aria-label="Draft preview"
                        className="min-h-[140px] max-h-[45vh] overflow-y-auto rounded-md border border-border bg-background/60 p-3"
                    >
                        {draft ? (
                            <ChatMarkdown content={draft} className="text-foreground" />
                        ) : streaming ? (
                            <div className="flex items-center gap-2 text-xs text-muted-foreground">
                                <Spinner size="sm" /> Drafting…
                            </div>
                        ) : (
                            <p className="text-xs text-muted-foreground">The draft appears here. Generate it, read it, then insert it.</p>
                        )}
                    </div>

                    <DialogFooter className="gap-2 sm:justify-between">
                        <div className="flex gap-2">
                            {streaming ? (
                                <Button type="button" variant="outline" size="sm" onClick={stop}>
                                    <Square className="h-3.5 w-3.5" /> Stop
                                </Button>
                            ) : (
                                <Button type="button" variant="outline" size="sm" onClick={generate}>
                                    <Sparkles className="h-3.5 w-3.5" /> {draft ? 'Regenerate' : 'Generate'}
                                </Button>
                            )}
                        </div>
                        <div className="flex gap-2">
                            <Button type="button" variant="ghost" size="sm" onClick={close}>Discard</Button>
                            {modes.map((mode, i) => (
                                <Button
                                    key={mode}
                                    type="button"
                                    size="sm"
                                    variant={i === 0 ? 'default' : 'secondary'}
                                    disabled={!ready}
                                    onClick={() => apply(mode)}
                                >
                                    {APPLY_LABEL[mode]}
                                </Button>
                            ))}
                        </div>
                    </DialogFooter>
                    <ChatMarkdownStyles />
                </DialogContent>
            </Dialog>
        </>
    );
}
