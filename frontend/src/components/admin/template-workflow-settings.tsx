'use client';

/**
 * Admin → Policies → Template workflow (docs/configurable-statuses.md §4).
 *
 * The workflow is fixed (Draft → Submitted → Published, plus Archived);
 * admins rename and recolour the states and choose, per library, whether a
 * submission needs a reviewer. With review off, the author's Submit publishes.
 */

import { useState } from 'react';
import { GitPullRequestArrow } from 'lucide-react';
import { toast } from 'sonner';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Spinner } from '@/components/ui/spinner';
import { Switch } from '@/components/ui/switch';
import { ReadOnlyNotice } from '@/components/admin/read-only-notice';
import { getErrorMessage } from '@/lib/api';
import { TEMPLATE_STATUS_ORDER, templateStatusStyle, type TemplateLibrary } from '@/lib/template-status';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useTemplateWorkflow, useUpdateTemplateWorkflow } from '@/lib/hooks/use-template-workflow';
import type { TemplateStatus } from '@/lib/types';
import { QueryError } from '@/components/ui/query-error';

const LIBRARIES: { key: TemplateLibrary; label: string; hint: string }[] = [
    { key: 'finding', label: 'Finding templates', hint: 'Curated by manage_finding_templates' },
    { key: 'testcase', label: 'Test case templates', hint: 'Curated by manage_testcase_templates' },
    { key: 'runbook', label: 'Runbooks', hint: 'Curated by runbook_edit' },
];

const MEANING: Record<TemplateStatus, string> = {
    DRAFT: 'Being written; only its author sees it.',
    SUBMITTED: 'Waiting for a curator to publish or send it back.',
    PUBLISHED: 'Available to everyone.',
    ARCHIVED: 'Retired: hidden from pickers; existing records keep working.',
};

function LabelInput({ value, disabled, onSave, status }: {
    value: string; disabled: boolean; onSave: (v: string) => void; status: TemplateStatus;
}) {
    const [text, setText] = useState(value);
    const [prev, setPrev] = useState(value);
    if (value !== prev) { setPrev(value); setText(value); }
    const commit = () => {
        const v = text.trim();
        if (!v) setText(value);
        else if (v !== value) onSave(v);
    };
    return (
        <Input value={text} disabled={disabled} maxLength={50} aria-label={`Label of ${status}`}
            onChange={e => setText(e.target.value)} onBlur={commit}
            onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }}
            className="h-8 text-sm" />
    );
}

export function TemplateWorkflowSettings() {
    const workflow = useTemplateWorkflow();
    const canManage = useGlobalPermission('manage_site_settings');
    const update = useUpdateTemplateWorkflow();

    const save = async (body: Parameters<typeof update.mutateAsync>[0], ok?: string) => {
        try {
            await update.mutateAsync(body);
            if (ok) toast.success(ok);
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to save the template workflow'));
        }
    };

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                    <GitPullRequestArrow className="h-4 w-4 text-sky-400" />
                    Template workflow
                </CardTitle>
                <CardDescription>
                    Finding templates, test case templates and runbooks share one fixed workflow. Rename and
                    recolour its states here, and choose which libraries need a reviewer before something goes live.
                </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
                {!canManage && <ReadOnlyNotice permission="manage_site_settings" />}
                {workflow.isError ? (
                    // Not the form: the built-in defaults would be saved over the real workflow.
                    <QueryError title="Couldn't load the template workflow" error={workflow.error} onRetry={() => { void workflow.refetch(); }} />
                ) : workflow.isLoading ? <Spinner /> : (
                    <>
                        <div className="rounded-lg border border-slate-800 divide-y divide-slate-800">
                            {TEMPLATE_STATUS_ORDER.map(key => {
                                const s = workflow.statuses[key];
                                return (
                                    <div key={key} className="grid grid-cols-[auto_minmax(8rem,14rem)_1fr] items-center gap-3 p-2">
                                        <label className="relative cursor-pointer" title="Colour">
                                            <span className="block h-8 w-8 rounded-md border border-slate-700" style={{ backgroundColor: s.color }} />
                                            <input type="color" aria-label={`Colour of ${s.label}`} value={s.color} disabled={!canManage}
                                                onChange={e => save({ statuses: { [key]: { color: e.target.value } } })}
                                                className="absolute inset-0 opacity-0 cursor-pointer disabled:cursor-default" />
                                        </label>
                                        <div className="space-y-0.5">
                                            <LabelInput value={s.label} status={key} disabled={!canManage}
                                                onSave={label => save({ statuses: { [key]: { label } } }, 'Status renamed')} />
                                            <p className="font-mono text-[10px] text-muted-foreground px-1">{key}</p>
                                        </div>
                                        <div className="flex items-center gap-3 min-w-0">
                                            <span className="rounded-md border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider shrink-0"
                                                style={templateStatusStyle(s.color)}>{s.label}</span>
                                            <span className="text-xs text-muted-foreground truncate">{MEANING[key]}</span>
                                        </div>
                                    </div>
                                );
                            })}
                        </div>

                        <div className="space-y-2">
                            <Label className="text-xs uppercase tracking-wider text-muted-foreground">Require review</Label>
                            <div className="rounded-lg border border-slate-800 divide-y divide-slate-800">
                                {LIBRARIES.map(lib => (
                                    <div key={lib.key} className="flex items-center justify-between gap-3 p-3">
                                        <div>
                                            <p className="text-sm text-slate-200">{lib.label}</p>
                                            <p className="text-[11px] text-muted-foreground">
                                                {workflow.require_review[lib.key]
                                                    ? `Submit sends it to the review queue; curators are notified. ${lib.hint}.`
                                                    : 'Submit publishes straight away (no reviewer).'}
                                            </p>
                                        </div>
                                        <Switch checked={workflow.require_review[lib.key]} disabled={!canManage || update.isPending}
                                            aria-label={`${lib.label} require review`}
                                            onCheckedChange={on => save({ require_review: { [lib.key]: on } },
                                                `${lib.label}: review ${on ? 'required' : 'off'}`)} />
                                    </div>
                                ))}
                            </div>
                        </div>
                    </>
                )}
            </CardContent>
        </Card>
    );
}
