'use client';

/**
 * "Template changed since this was created" on a finding / test case made
 * from a template: shown when the template has a newer published revision
 * than the one the record was made from, with a link to the diff.
 */

import { useState } from 'react';
import { History } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { TemplateHistoryDialog, fieldLabel } from '@/components/templates/template-history-dialog';
import { useTemplateDrift } from '@/lib/hooks/use-template-history';

export function TemplateDriftBanner({ kind, recordId, templateId }: {
    kind: 'finding' | 'testcase';
    recordId: string;
    /** The record's source_template_id: nothing is fetched without one. */
    templateId?: string | null;
}) {
    const { data } = useTemplateDrift(kind, recordId, !!templateId);
    const [open, setOpen] = useState(false);
    if (!templateId || !data?.visible || !data.changed) return null;
    const noun = kind === 'finding' ? 'finding' : 'test case';
    return (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 flex items-center gap-3 flex-wrap">
            <History className="h-4 w-4 text-amber-400 shrink-0" />
            <p className="text-sm text-slate-200 flex-1 min-w-0">
                The template &ldquo;{data.template_title}&rdquo; has changed since this {noun} was created
                {data.created_from_revision != null && data.current_revision != null
                    ? <> (revision {data.created_from_revision} → {data.current_revision})</> : null}
                {data.changed_fields.length > 0 && (
                    <span className="text-muted-foreground">: {data.changed_fields.map(fieldLabel).join(', ')}</span>
                )}.
            </p>
            <Button size="sm" variant="outline" className="border-amber-500/40 text-amber-300 hover:bg-amber-500/10"
                onClick={() => setOpen(true)}>
                View changes
            </Button>
            <TemplateHistoryDialog kind={kind} templateId={templateId} templateName={data.template_title ?? undefined}
                open={open} onOpenChange={setOpen}
                initialFrom={data.created_from_revision} initialTo={data.current_revision} />
        </div>
    );
}
