'use client';

/**
 * Admin → Policies → Page reminders. Each slot is a banner on one
 * engagement tab or main page (components/page-reminder.tsx): switch it on
 * or off, and set its title, Markdown text and tone with a live preview.
 * The switch saves at once; text edits save with the Save button.
 */

import { useState } from 'react';
import { BellRing, ChevronDown, ChevronRight, RotateCcw } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { Switch } from '@/components/ui/switch';
import { Textarea } from '@/components/ui/textarea';
import { ReadOnlyNotice } from '@/components/admin/read-only-notice';
import { PageReminderBanner } from '@/components/page-reminder';
import { getErrorMessage } from '@/lib/api';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import {
    usePageReminderSettings, useUpdatePageReminders,
    type PageReminderSlot, type PageReminderTone, type PageReminderUpdate,
} from '@/lib/hooks/use-page-reminders';
import { QueryError } from '@/components/ui/query-error';

function SlotEditor({ slot, canManage, textMax, titleMax, save, saving }: {
    slot: PageReminderSlot; canManage: boolean; textMax: number; titleMax: number;
    save: (key: string, body: PageReminderUpdate, ok?: string) => Promise<boolean>; saving: boolean;
}) {
    const [title, setTitle] = useState(slot.title);
    const [text, setText] = useState(slot.text);
    const [tone, setTone] = useState<PageReminderTone>(slot.tone);
    const dirty = title !== slot.title || text !== slot.text || tone !== slot.tone;
    const isDefault = slot.title === slot.default_title && slot.text === slot.default_text && slot.tone === slot.default_tone;
    const reset = () => { setTitle(slot.default_title); setText(slot.default_text); setTone(slot.default_tone); };

    return (
        <div className="space-y-3 p-3 pt-0">
            <div className="grid gap-3 sm:grid-cols-[1fr_10rem]">
                <div className="space-y-1">
                    <Label htmlFor={`rem-title-${slot.key}`} className="text-xs">Title</Label>
                    <Input id={`rem-title-${slot.key}`} value={title} placeholder="Optional" maxLength={titleMax} disabled={!canManage}
                        onChange={(e) => setTitle(e.target.value)} className="h-8 text-sm" />
                </div>
                <div className="space-y-1">
                    <Label className="text-xs">Tone</Label>
                    <Select value={tone} onValueChange={(v) => setTone(v as PageReminderTone)} disabled={!canManage}>
                        <SelectTrigger className="h-8 text-sm" aria-label={`${slot.label} tone`}><SelectValue /></SelectTrigger>
                        <SelectContent>
                            <SelectItem value="info">Info</SelectItem>
                            <SelectItem value="warning">Warning</SelectItem>
                        </SelectContent>
                    </Select>
                </div>
            </div>
            <div className="space-y-1">
                <div className="flex items-baseline justify-between">
                    <Label htmlFor={`rem-text-${slot.key}`} className="text-xs">Text (Markdown)</Label>
                    <span className="text-[10px] text-muted-foreground tabular-nums">{text.length} / {textMax}</span>
                </div>
                <Textarea id={`rem-text-${slot.key}`} value={text} maxLength={textMax} rows={4} disabled={!canManage}
                    onChange={(e) => setText(e.target.value)} className="text-sm font-mono" />
            </div>
            <div className="space-y-1">
                <Label className="text-xs text-muted-foreground">Preview</Label>
                {text.trim()
                    ? <PageReminderBanner reminder={{ title, text, tone }} />
                    : <p className="text-xs text-muted-foreground italic">No text: the banner isn&apos;t shown.</p>}
            </div>
            {canManage && (
                <div className="flex items-center justify-end gap-2">
                    {!isDefault || dirty ? (
                        <Button type="button" variant="ghost" size="sm" onClick={reset} className="text-muted-foreground">
                            <RotateCcw className="h-3.5 w-3.5 mr-1.5" /> Default text
                        </Button>
                    ) : null}
                    <Button type="button" size="sm" disabled={!dirty || saving}
                        onClick={() => save(slot.key, { title, text, tone }, `${slot.label} reminder saved`)}>
                        Save
                    </Button>
                </div>
            )}
        </div>
    );
}

export function PageReminderSettings() {
    const canManage = useGlobalPermission('manage_site_settings');
    const { data, isLoading, isError, error, refetch } = usePageReminderSettings();
    const update = useUpdatePageReminders();
    const [open, setOpen] = useState<string | null>(null);

    const save = async (key: string, body: PageReminderUpdate, ok?: string) => {
        try {
            await update.mutateAsync({ [key]: body });
            if (ok) toast.success(ok);
            return true;
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to save the reminder'));
            return false;
        }
    };

    const groups = new Map<string, PageReminderSlot[]>();
    for (const s of data?.slots ?? []) groups.set(s.group, [...(groups.get(s.group) ?? []), s]);

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                    <BellRing className="h-4 w-4 text-sky-400" />
                    Page reminders
                </CardTitle>
                <CardDescription>
                    A banner at the top of an engagement tab or main page, for everyone who opens it. Switch a
                    reminder on and give it some text; users can hide one for the rest of their session.
                </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
                {!canManage && <ReadOnlyNotice permission="manage_site_settings" />}
                {isError ? (
                    <QueryError title="Couldn't load the page reminders" error={error} onRetry={() => { void refetch(); }} />
                ) : isLoading || !data ? <Spinner /> : [...groups].map(([group, slots]) => (
                    <div key={group} className="space-y-2">
                        <Label className="text-xs uppercase tracking-wider text-muted-foreground">{group}</Label>
                        <div className="rounded-lg border border-slate-800 divide-y divide-slate-800">
                            {slots.map((s) => {
                                const expanded = open === s.key;
                                return (
                                    <div key={s.key}>
                                        <div className="flex items-center gap-3 p-3">
                                            <button type="button" onClick={() => setOpen(expanded ? null : s.key)}
                                                aria-expanded={expanded} aria-label={`Edit the ${s.label} reminder`}
                                                className="flex min-w-0 flex-1 items-center gap-2 text-left">
                                                {expanded
                                                    ? <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" />
                                                    : <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />}
                                                <span className="text-sm text-slate-200 shrink-0">{s.label}</span>
                                                <span className="truncate text-xs text-muted-foreground">
                                                    {s.text.trim() ? (s.title || s.text) : 'No text'}
                                                </span>
                                            </button>
                                            {s.text.trim() && (
                                                <span className={s.tone === 'warning'
                                                    ? 'text-[10px] font-semibold uppercase text-amber-500'
                                                    : 'text-[10px] font-semibold uppercase text-sky-400'}>{s.tone}</span>
                                            )}
                                            <Switch checked={s.enabled} disabled={!canManage || update.isPending}
                                                aria-label={`${s.group} ${s.label} reminder on`}
                                                onCheckedChange={(on) => save(s.key, { enabled: on },
                                                    `${s.label} reminder ${on ? 'on' : 'off'}`)} />
                                        </div>
                                        {expanded && (
                                            <SlotEditor key={`${s.title}\u0000${s.text}\u0000${s.tone}`} slot={s}
                                                canManage={canManage} textMax={data.text_max} titleMax={data.title_max}
                                                save={save} saving={update.isPending} />
                                        )}
                                    </div>
                                );
                            })}
                        </div>
                    </div>
                ))}
            </CardContent>
        </Card>
    );
}
