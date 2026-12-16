'use client';

/**
 * Applying a finding template on the edit page: the template's text replaces
 * the finding's (as before), and its defaults (severity, score, tags) are
 * offered one by one, since the finding already has its own values. The
 * finding is linked to the template either way (where used, changed since).
 */

import { useState } from 'react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { SEVERITY_BADGE } from '@/lib/severity';
import type { PickerTemplate } from '@/lib/hooks/use-template-picker';
import type { TemplateDefaultChanges } from '@/lib/template-defaults';

export interface TemplateApplyChoice {
    severity: boolean;
    score: boolean;
    tags: boolean;
}

const sevLabel = (s: string) => s.charAt(0) + s.slice(1).toLowerCase();
const fmtScore = (s: { score: number | null; vector: string }) =>
    [s.score != null ? String(s.score) : null, s.vector || null].filter(Boolean).join(' · ') || 'none';

export function FindingTemplateApplyDialog({
    template, changes, tagName, modelLabel, onApply, onCancel,
}: {
    /** The picked template; null = closed. */
    template: PickerTemplate | null;
    changes: TemplateDefaultChanges | null;
    tagName: (id: string) => string;
    modelLabel: (id: string) => string;
    onApply: (choice: TemplateApplyChoice) => void;
    onCancel: () => void;
}) {
    // Severity and score are the finding's own call: off until ticked. Tags
    // only add, so they start on. (The caller keys this by template, so each
    // pick starts fresh.)
    const [choice, setChoice] = useState<TemplateApplyChoice>({ severity: false, score: false, tags: true });
    const toggle = (k: keyof TemplateApplyChoice) => (v: boolean | 'indeterminate') =>
        setChoice(c => ({ ...c, [k]: v === true }));
    const offers = !!changes && (!!changes.severity || !!changes.score || changes.addTagIds.length > 0);

    return (
        <Dialog open={!!template} onOpenChange={o => { if (!o) onCancel(); }}>
            <DialogContent className="max-w-lg">
                <DialogHeader>
                    <DialogTitle>Apply template</DialogTitle>
                    <DialogDescription>
                        &ldquo;{template?.title}&rdquo; replaces the title, category, description, impact,
                        mitigations, references and ATT&amp;CK techniques, and links this finding to the template.
                    </DialogDescription>
                </DialogHeader>
                {offers && changes ? (
                    <div className="space-y-3">
                        <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Also apply the template&apos;s defaults</p>
                        {changes.severity && (
                            <div className="flex items-start gap-3">
                                <Checkbox id="tpl-apply-severity" checked={choice.severity} onCheckedChange={toggle('severity')} className="mt-0.5" />
                                <Label htmlFor="tpl-apply-severity" className="text-sm font-normal leading-snug cursor-pointer">
                                    Severity{' '}
                                    <Badge variant="outline" className={SEVERITY_BADGE[changes.severity.to]}>{sevLabel(changes.severity.to)}</Badge>
                                    <span className="text-muted-foreground"> (currently {sevLabel(changes.severity.from)})</span>
                                </Label>
                            </div>
                        )}
                        {changes.score && (
                            <div className="flex items-start gap-3">
                                <Checkbox id="tpl-apply-score" checked={choice.score} onCheckedChange={toggle('score')} className="mt-0.5" />
                                <Label htmlFor="tpl-apply-score" className="text-sm font-normal leading-snug cursor-pointer">
                                    {changes.score.modelId ? `${modelLabel(changes.score.modelId)} score` : 'Score'}{' '}
                                    <span className="font-mono text-xs text-white">{fmtScore(changes.score.to)}</span>
                                    <span className="text-muted-foreground"> (currently {fmtScore(changes.score.from)})</span>
                                    {changes.score.modelId && (
                                        <span className="block text-xs text-muted-foreground">With its scoring inputs: the severity follows the score.</span>
                                    )}
                                </Label>
                            </div>
                        )}
                        {changes.addTagIds.length > 0 && (
                            <div className="flex items-start gap-3">
                                <Checkbox id="tpl-apply-tags" checked={choice.tags} onCheckedChange={toggle('tags')} className="mt-0.5" />
                                <Label htmlFor="tpl-apply-tags" className="text-sm font-normal leading-snug cursor-pointer">
                                    Add {changes.addTagIds.length === 1 ? 'tag' : 'tags'}{' '}
                                    <span className="text-white">{changes.addTagIds.map(tagName).join(', ')}</span>
                                </Label>
                            </div>
                        )}
                    </div>
                ) : null}
                <DialogFooter>
                    <Button variant="ghost" onClick={onCancel}>Cancel</Button>
                    <Button onClick={() => onApply(choice)}>Apply</Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}
