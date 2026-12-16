'use client';

/**
 * "Template notes": a template's internal-only operator notes (gotchas, what
 * evidence to capture, how to verify), shown to operators and never in a
 * report. On a finding / test case made from a template they're read live
 * from the template (the template-drift route, which returns them only while
 * the viewer can see the template), so an edit reaches existing records.
 * In the create flow they come with the picked template.
 */

import { Lock, NotebookPen } from 'lucide-react';
import { Card, CardContent } from '@/components/ui/card';
import { CollapsibleSection } from '@/components/ui/collapsible-section';
import { Label } from '@/components/ui/label';
import { MarkdownEditor, MarkdownPreview } from '@/components/ui/markdown-editor';
import { useTemplateDrift } from '@/lib/hooks/use-template-history';
import { cn } from '@/lib/utils';

export function TemplateNotesCallout({ notes, templateTitle, className, defaultOpen = true }: {
    notes: string | null | undefined;
    templateTitle?: string | null;
    className?: string;
    defaultOpen?: boolean;
}) {
    if (!notes?.trim()) return null;
    return (
        <div className={cn('rounded-lg border border-border bg-card px-4 py-2', className)}>
            <CollapsibleSection
                title={templateTitle ? `Template notes: ${templateTitle}` : 'Template notes'}
                icon={NotebookPen}
                iconColor="text-primary"
                defaultOpen={defaultOpen}
                right={
                    <span className="flex items-center gap-1 text-[11px] text-muted-foreground shrink-0"
                        title="Internal to the team: never copied onto the record or into a report">
                        <Lock className="h-3 w-3" /> Internal: never in reports
                    </span>
                }
                contentClassName="pb-2"
            >
                <MarkdownPreview value={notes} />
            </CollapsibleSection>
        </div>
    );
}

/** On a record's detail page: its source template's current notes, if any
 *  and if the viewer can see that template. Starts collapsed: a reference
 *  operators open when they need it, not part of the record. */
export function TemplateNotesPanel({ kind, recordId, templateId, className }: {
    kind: 'finding' | 'testcase';
    recordId: string;
    /** The record's source_template_id: nothing is fetched without one. */
    templateId?: string | null;
    className?: string;
}) {
    // Same query (and cache entry) as TemplateDriftBanner.
    const { data } = useTemplateDrift(kind, recordId, !!templateId);
    if (!templateId || !data?.visible) return null;
    return <TemplateNotesCallout notes={data.internal_notes} templateTitle={data.template_title} className={className} defaultOpen={false} />;
}

/** The template editors' field. No Draft with AI and no template variables:
 *  the notes are for the team and never reach a record or a report. */
export function InternalNotesCard({ value, onChange, noun }: {
    value: string;
    onChange: (v: string) => void;
    /** "finding" / "test case": the records made from the template. */
    noun: string;
}) {
    return (
        <Card className="border-dashed border-border bg-card">
            <CardContent className="p-6 space-y-2">
                <Label htmlFor="template-internal-notes" className="flex items-center gap-2">
                    <Lock className="h-3.5 w-3.5 text-muted-foreground" />
                    Internal notes (never in reports)
                </Label>
                <p className="text-xs text-muted-foreground">
                    Reminders for operators: gotchas, what evidence to capture, how to verify. Shown in the template
                    picker and on each {noun} made from this template; never copied onto the {noun}, into a report or
                    into a client export.
                </p>
                <MarkdownEditor
                    id="template-internal-notes"
                    imageScope="library"
                    value={value}
                    onChange={onChange}
                    placeholder="e.g. Capture the full request and response; confirm on a second host before reporting..."
                    minHeight="120px"
                />
            </CardContent>
        </Card>
    );
}
