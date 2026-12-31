'use client';

import { useRef, useState, type ChangeEvent, type FocusEvent } from 'react';
import { ImageUp, Lock, Mail, Palette, RotateCcw, Save, Send, Trash2, Undo2 } from 'lucide-react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { QueryError } from '@/components/ui/query-error';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Textarea } from '@/components/ui/textarea';
import { apiErrorMessage } from '@/lib/api';
import { useDebounce } from '@/lib/hooks/use-debounce';
import {
    useDeleteEmailLogo, useEmailPreview, useEmailTemplates, useResetEmailText, useSaveEmailBranding,
    useSaveEmailText, useSendEmailSample, useUploadEmailLogo, type EmailBranding, type EmailDraft,
} from '@/lib/hooks/use-email-templates';
import { useNavigationGuard } from '@/lib/hooks/use-navigation-guard';
import { cn, timeAgo } from '@/lib/utils';

const BRANDING = 'branding';
const EMPTY: EmailDraft = { fields: {}, branding: {} };
const LOGO_MAX = 512 * 1024;

/**
 * Admin → Email → Templates: the text and branding of the emails RedWire
 * sends. Plain text only; the server renders the preview with the same code
 * that sends the email, and always adds the links and security wording.
 */
export function EmailTemplateSettings({ canManage }: { canManage: boolean }) {
    const { data, isPending, isError, error, refetch } = useEmailTemplates();
    const saveText = useSaveEmailText();
    const resetText = useResetEmailText();
    const saveBranding = useSaveEmailBranding();
    const uploadLogo = useUploadEmailLogo();
    const deleteLogo = useDeleteEmailLogo();
    const sendSample = useSendEmailSample();
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const [selected, setSelected] = useState(BRANDING);
    // Only what differs from the saved values.
    const [draft, setDraft] = useState<EmailDraft>(EMPTY);
    const [view, setView] = useState<'html' | 'phone' | 'text'>('html');
    const lastField = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null);
    const fileInput = useRef<HTMLInputElement>(null);

    const type = data?.types.find(t => t.key === selected);
    const previewKey = type?.key ?? 'notification';
    const debounced = useDebounce(draft, 350);
    const preview = useEmailPreview(previewKey, debounced, !!data);
    const errors = preview.data?.errors ?? {};
    const isDirty = Object.keys(draft.fields).length > 0 || Object.keys(draft.branding).length > 0;
    const saving = saveText.isPending || saveBranding.isPending;
    useNavigationGuard(isDirty, confirm);

    if (isError) return <QueryError title="Couldn't load the email templates" error={error} onRetry={() => { void refetch(); }} />;
    if (isPending) return <Skeleton className="h-96 w-full" />;

    const branding = { ...data.branding, ...draft.branding };

    const setField = (name: string, value: string) => setDraft(d => {
        const f = type!.fields.find(x => x.name === name)!;
        const fields = { ...d.fields };
        if (value === (f.override ?? f.default)) delete fields[name]; else fields[name] = value;
        return { ...d, fields };
    });
    const setBranding = <K extends keyof EmailBranding>(name: K, value: EmailBranding[K]) => setDraft(d => {
        const next = { ...d.branding };
        if (value === data.branding[name]) delete next[name]; else next[name] = value;
        return { ...d, branding: next };
    });

    const select = async (key: string) => {
        if (key === selected) return;
        if (isDirty) {
            const ok = await confirm({
                title: 'Discard unsaved changes?',
                description: 'Your edits have not been saved.',
                confirmLabel: 'Discard',
                variant: 'warning',
            });
            if (ok !== true) return;
        }
        setDraft(EMPTY);
        lastField.current = null;
        setSelected(key);
    };

    const save = async () => {
        try {
            if (type) await saveText.mutateAsync({ key: type.key, fields: draft.fields });
            else await saveBranding.mutateAsync(draft.branding);
            setDraft(EMPTY);
            toast.success(type ? `Saved the “${type.label}” email` : 'Saved the email branding');
        } catch (e) {
            toast.error(apiErrorMessage(e, 'Could not save the email template'));
        }
    };

    const reset = async () => {
        if (!type) return;
        const ok = await confirm({
            title: 'Reset to the default text?',
            description: `Your text for the “${type.label}” email is removed and the default is used again.`,
            confirmLabel: 'Reset',
            variant: 'warning',
        });
        if (ok !== true) return;
        try {
            await resetText.mutateAsync(type.key);
            setDraft(EMPTY);
            toast.success(`The “${type.label}” email is back to the default`);
        } catch (e) {
            toast.error(apiErrorMessage(e, 'Could not reset the email'));
        }
    };

    const pickLogo = async (file: File | undefined) => {
        if (!file) return;
        if (file.size > LOGO_MAX) { toast.error('The logo is too large: at most 512 KB.'); return; }
        try {
            await uploadLogo.mutateAsync(file);
            setDraft(d => {
                const next = { ...d.branding };
                delete next.logo;
                return { ...d, branding: next };
            });
            toast.success('Logo uploaded');
        } catch (e) {
            toast.error(apiErrorMessage(e, 'Could not upload the logo'));
        }
    };

    const removeLogo = async () => {
        const ok = await confirm({
            title: 'Delete the uploaded logo?',
            description: 'Emails go back to the RedWire logo.',
            confirmLabel: 'Delete',
            variant: 'destructive',
        });
        if (ok !== true) return;
        try {
            await deleteLogo.mutateAsync();
            toast.success('Logo deleted');
        } catch (e) {
            toast.error(apiErrorMessage(e, 'Could not delete the logo'));
        }
    };

    const test = async () => {
        try {
            const r = await sendSample.mutateAsync({ key: previewKey, draft });
            if (r.success) toast.success(r.message); else toast.error(r.message);
        } catch (e) {
            toast.error(apiErrorMessage(e, 'Could not send the test email'));
        }
    };

    const insertVariable = (name: string) => {
        const el = lastField.current;
        if (!el || !type) { toast.info('Click into a field first'); return; }
        const token = `{{ ${name} }}`;
        const start = el.selectionStart ?? el.value.length;
        const end = el.selectionEnd ?? start;
        setField(el.name, el.value.slice(0, start) + token + el.value.slice(end));
        requestAnimationFrame(() => { el.focus(); el.setSelectionRange(start + token.length, start + token.length); });
    };

    const fieldError = (name: string) => errors[name] && (
        <p role="alert" className="text-xs text-red-400">This {errors[name]}.</p>
    );

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base text-slate-100">
                    <Mail className="h-4 w-4 text-primary" /> Email templates
                </CardTitle>
                <CardDescription>
                    The wording and branding of the emails RedWire sends. Links and security wording are always added for you.
                </CardDescription>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-4 xl:grid-cols-[200px_minmax(0,1fr)_minmax(0,1.2fr)]">
                <nav aria-label="Email templates" className="h-fit rounded-md border border-slate-800 bg-slate-950/40 p-2">
                    {[{ key: BRANDING, label: 'Branding & detail', custom: false },
                        ...data.types.map(t => ({ key: t.key, label: t.label, custom: t.fields.some(f => f.override !== null) })),
                    ].map(item => (
                        <button
                            key={item.key}
                            type="button"
                            onClick={() => { void select(item.key); }}
                            aria-current={item.key === selected ? 'true' : undefined}
                            className={cn(
                                'flex w-full items-center justify-between gap-2 rounded px-2 py-1.5 text-left text-xs transition-colors',
                                item.key === selected ? 'bg-primary/15 text-primary' : 'text-slate-300 hover:bg-accent hover:text-slate-100',
                            )}
                        >
                            <span className="truncate">{item.label}</span>
                            {item.custom && <span className="shrink-0 rounded bg-primary/20 px-1.5 text-[10px] text-primary">custom</span>}
                        </button>
                    ))}
                </nav>

                <div className="min-w-0 space-y-4">
                    {type ? (
                        <>
                            <div>
                                <h3 className="text-sm font-semibold text-slate-100">{type.label}</h3>
                                <p className="mt-1 text-xs text-muted-foreground">{type.description}</p>
                                {type.updated_at && (
                                    <p className="mt-0.5 text-[11px] text-slate-500">
                                        Changed {timeAgo(type.updated_at)}{type.updated_by_username ? ` by ${type.updated_by_username}` : ''}
                                    </p>
                                )}
                            </div>
                            {type.ignored_fields.length > 0 && (
                                <p role="alert" className="rounded-md border border-amber-500/30 bg-amber-500/10 p-2 text-xs text-amber-300">
                                    Saved text for {type.ignored_fields.join(', ')} can no longer be used, so the default is sent. Save a change, or reset, to clear this.
                                </p>
                            )}
                            {type.fields.map(f => {
                                const props = {
                                    id: `email-${f.name}`,
                                    name: f.name,
                                    value: draft.fields[f.name] ?? f.override ?? f.default,
                                    maxLength: f.max_length,
                                    disabled: !canManage,
                                    'aria-invalid': !!errors[f.name],
                                    onFocus: (e: FocusEvent<HTMLInputElement | HTMLTextAreaElement>) => { lastField.current = e.currentTarget; },
                                    onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setField(f.name, e.target.value),
                                };
                                return (
                                    <div key={`${type.key}.${f.name}`} className="space-y-1.5">
                                        <Label htmlFor={props.id} className="text-xs text-slate-300">{f.label}</Label>
                                        {f.multiline ? <Textarea rows={3} {...props} /> : <Input {...props} />}
                                        {fieldError(f.name) || (f.help && <p className="text-[11px] text-slate-500">{f.help}</p>)}
                                    </div>
                                );
                            })}
                            {canManage && (
                                <div className="space-y-1.5">
                                    <p className="text-xs text-slate-300">Insert a variable</p>
                                    <div className="flex flex-wrap gap-1.5">
                                        {type.variables.map(v => (
                                            <button
                                                key={v.name}
                                                type="button"
                                                title={v.description}
                                                onMouseDown={e => e.preventDefault()}
                                                onClick={() => insertVariable(v.name)}
                                                className="rounded border border-slate-700 bg-slate-800/50 px-1.5 py-0.5 font-mono text-[11px] text-slate-300 hover:bg-accent"
                                            >
                                                {v.name}
                                            </button>
                                        ))}
                                    </div>
                                </div>
                            )}
                            <div className="rounded-md border border-slate-800 bg-slate-950/30 p-3 text-xs text-slate-400">
                                <p className="mb-1 flex items-center gap-1.5 font-medium text-slate-300"><Lock className="h-3.5 w-3.5" /> Always included</p>
                                <ul className="list-disc space-y-0.5 pl-5">{type.locked.map(l => <li key={l}>{l}</li>)}</ul>
                            </div>
                        </>
                    ) : (
                        <>
                            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100"><Palette className="h-4 w-4" /> Branding &amp; detail</h3>
                            <div className="space-y-1.5">
                                <Label htmlFor="email-content-level" className="text-xs text-slate-300">Detail in emails</Label>
                                <Select value={branding.content_level} disabled={!canManage}
                                    onValueChange={v => setBranding('content_level', v as EmailBranding['content_level'])}>
                                    <SelectTrigger id="email-content-level"><SelectValue /></SelectTrigger>
                                    <SelectContent>
                                        <SelectItem value="full">Full: titles and messages</SelectItem>
                                        <SelectItem value="minimal">Minimal: what kind of event, and a link</SelectItem>
                                    </SelectContent>
                                </Select>
                                <p className="text-[11px] text-slate-500">
                                    Minimal keeps finding titles, engagement names and client names out of email. Engagements with
                                    classification markings always use it.
                                </p>
                            </div>
                            {([['product_name', 'Product name', 60], ['tagline', 'Tagline', 100]] as const).map(([name, label, max]) => (
                                <div key={name} className="space-y-1.5">
                                    <Label htmlFor={`email-${name}`} className="text-xs text-slate-300">{label}</Label>
                                    <Input id={`email-${name}`} value={branding[name]} maxLength={max} disabled={!canManage}
                                        aria-invalid={!!errors[`branding.${name}`]} onChange={e => setBranding(name, e.target.value)} />
                                    {fieldError(`branding.${name}`)}
                                </div>
                            ))}
                            <div className="space-y-1.5">
                                <Label htmlFor="email-footer" className="text-xs text-slate-300">Footer</Label>
                                <Textarea id="email-footer" rows={2} value={branding.footer} maxLength={300} disabled={!canManage}
                                    placeholder="Optional, e.g. who to contact" aria-invalid={!!errors['branding.footer']}
                                    onChange={e => setBranding('footer', e.target.value)} />
                                {fieldError('branding.footer')}
                            </div>
                            <div className="space-y-1.5">
                                <Label htmlFor="email-accent" className="text-xs text-slate-300">Accent colour</Label>
                                <div className="flex items-center gap-2">
                                    <input type="color" aria-label="Pick the accent colour" disabled={!canManage}
                                        value={/^#[0-9a-f]{6}$/i.test(branding.accent) ? branding.accent : data.branding.accent}
                                        onChange={e => setBranding('accent', e.target.value)}
                                        className="h-9 w-12 rounded border border-slate-700 bg-slate-900" />
                                    <Input id="email-accent" value={branding.accent} maxLength={7} disabled={!canManage} className="w-32 font-mono"
                                        aria-invalid={!!errors['branding.accent']} onChange={e => setBranding('accent', e.target.value)} />
                                </div>
                                {fieldError('branding.accent')}
                            </div>
                            <div className="space-y-1.5">
                                <Label htmlFor="email-logo" className="text-xs text-slate-300">Logo</Label>
                                <Select value={branding.logo} disabled={!canManage} onValueChange={v => setBranding('logo', v as EmailBranding['logo'])}>
                                    <SelectTrigger id="email-logo"><SelectValue /></SelectTrigger>
                                    <SelectContent>
                                        <SelectItem value="default">RedWire logo</SelectItem>
                                        <SelectItem value="custom" disabled={!data.has_custom_logo}>Uploaded logo</SelectItem>
                                        <SelectItem value="none">No logo, product name as text</SelectItem>
                                    </SelectContent>
                                </Select>
                                {canManage && (
                                    <div className="flex flex-wrap gap-2 pt-1">
                                        <input ref={fileInput} type="file" accept="image/png,image/jpeg" className="hidden" aria-label="Logo file"
                                            onChange={e => { void pickLogo(e.target.files?.[0]); e.target.value = ''; }} />
                                        <Button type="button" variant="outline" size="sm" disabled={uploadLogo.isPending} onClick={() => fileInput.current?.click()}>
                                            <ImageUp className="mr-1.5 h-3.5 w-3.5" /> {data.has_custom_logo ? 'Replace logo' : 'Upload logo'}
                                        </Button>
                                        {data.has_custom_logo && (
                                            <Button type="button" variant="ghost" size="sm" disabled={deleteLogo.isPending} onClick={() => { void removeLogo(); }}>
                                                <Trash2 className="mr-1.5 h-3.5 w-3.5" /> Delete logo
                                            </Button>
                                        )}
                                    </div>
                                )}
                                <p className="text-[11px] text-slate-500">PNG or JPEG, at most 512 KB. It sits on a dark background and is used as soon as it uploads.</p>
                            </div>
                        </>
                    )}
                    {canManage && (
                        <div className="flex flex-wrap items-center gap-2 border-t border-slate-800 pt-3">
                            <Button size="sm" onClick={() => { void save(); }} disabled={!isDirty || saving}>
                                <Save className="mr-1.5 h-3.5 w-3.5" /> Save
                            </Button>
                            {isDirty && (
                                <Button variant="ghost" size="sm" onClick={() => setDraft(EMPTY)}>
                                    <Undo2 className="mr-1.5 h-3.5 w-3.5" /> Discard
                                </Button>
                            )}
                            {type && (type.ignored_fields.length > 0 || type.fields.some(f => f.override !== null)) && (
                                <Button variant="outline" size="sm" onClick={() => { void reset(); }} disabled={resetText.isPending}>
                                    <RotateCcw className="mr-1.5 h-3.5 w-3.5" /> Reset to default
                                </Button>
                            )}
                        </div>
                    )}
                </div>

                <section aria-label="Preview" className="min-w-0 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex gap-1" role="group" aria-label="Preview as">
                            {([['html', 'Desktop'], ['phone', 'Phone'], ['text', 'Plain text']] as const).map(([v, label]) => (
                                <Button key={v} type="button" size="sm" variant={view === v ? 'secondary' : 'ghost'} aria-pressed={view === v} onClick={() => setView(v)}>
                                    {label}
                                </Button>
                            ))}
                        </div>
                        {canManage && (
                            <Button type="button" variant="outline" size="sm" onClick={() => { void test(); }} disabled={sendSample.isPending}>
                                <Send className="mr-1.5 h-3.5 w-3.5" /> Send to me
                            </Button>
                        )}
                    </div>
                    {preview.isError ? (
                        <QueryError title="Couldn't load the preview" error={preview.error} onRetry={() => { void preview.refetch(); }} compact />
                    ) : (
                        <>
                            <p className="truncate rounded-md border border-slate-800 bg-slate-950/40 px-3 py-2 text-xs text-slate-300">
                                <span className="text-slate-500">Subject: </span>{preview.data?.subject}
                            </p>
                            {view === 'text' ? (
                                <pre className="h-[560px] overflow-auto whitespace-pre-wrap break-words rounded-md border border-slate-800 bg-slate-950/40 p-4 font-mono text-xs text-slate-300">
                                    {preview.data?.text}
                                </pre>
                            ) : (
                                // No scripts, forms, popups or same-origin access.
                                <iframe
                                    title="Email preview"
                                    sandbox=""
                                    srcDoc={preview.data?.html ?? ''}
                                    className={cn('h-[560px] w-full rounded-md border border-slate-800', view === 'phone' && 'mx-auto block max-w-[375px]')}
                                />
                            )}
                            <p className="text-[11px] text-slate-500">Example values, and your unsaved changes. Mail apps differ a little; send it to yourself to see yours.</p>
                        </>
                    )}
                    {isDirty && <Badge variant="outline" className="border-amber-500/40 text-[10px] text-amber-300">Unsaved changes</Badge>}
                </section>
                <ConfirmDialog />
            </CardContent>
        </Card>
    );
}
