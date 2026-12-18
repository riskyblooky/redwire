/**
 * templates/testcases/[id]/edit/page.tsx — Test Case Template Editor
 *
 * Create / edit form for test-case templates. Fields: title, category
 * (select from the configured types), description (MarkdownEditor),
 * steps (MarkdownEditor), expected result (MarkdownEditor), and internal
 * operator notes (shown to operators, never in reports or AI drafts).
 *
 * Route `[id]=new` enters create mode; any other ID loads the existing
 * template for editing. Gated on manage_testcase_templates (drafts: their creator).
 * Redirects to `/templates?tab=testcases` on save.
 */
'use client';

import { useFormFromQuery } from '@/lib/hooks/use-form-from-query';
import { useGlobalPermission, useGlobalPermissions } from '@/lib/hooks/use-permissions';
import { useState } from 'react';
import type { AiDraftTarget } from '@/lib/types';
import { useParams, useRouter } from 'next/navigation';
import { useAuthStore } from '@/stores/auth-store';
import {
    useTestCaseTemplate,
    useCreateTestCaseTemplate,
    useUpdateTestCaseTemplate,
    useSubmitTestCaseTemplate,
} from '@/lib/hooks/use-testcase-templates';
import { useTemplateWorkflow } from '@/lib/hooks/use-template-workflow';
import { useTemplateDuplicate } from '@/lib/hooks/use-template-duplicate';
import { TemplateStatusBadge } from '@/components/templates/template-status-badge';
import { ReviewerFeedbackBanner } from '@/components/templates/template-review';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { MarkdownEditor } from '@/components/ui/markdown-editor';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Card, CardContent } from '@/components/ui/card';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { toast } from 'sonner';
import { TechniquePicker } from '@/components/ui/technique-picker';
import { apiErrorMessage } from '@/lib/api';
import { cn } from '@/lib/utils';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useNavigationGuard } from '@/lib/hooks/use-navigation-guard';
import {
    ArrowLeft,
    Save,
    ClipboardList,
    Send,
    Copy,
} from 'lucide-react';
import { Spinner } from '@/components/ui/spinner';
import { AccessDenied } from '@/components/ui/access-denied';
import { UnsavedBadge } from '@/components/ui/unsaved-badge';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { typeSelectOptions } from '@/lib/type-style';
import { TemplateVariablesBar, useVariableInsertion } from '@/components/templates/template-variables';
import { InternalNotesCard } from '@/components/templates/template-notes-panel';
import { QueryError } from '@/components/ui/query-error';
import { EditLockBanner } from '@/components/collaboration/edit-lock-banner';
import { useEditPresence } from '@/lib/hooks/use-collaboration';

export default function TestCaseTemplateEditPage() {
    const params = useParams();
    const router = useRouter();
    const { user } = useAuthStore();
    const isNew = params?.id === 'new';
    const templateId = isNew ? undefined : params?.id as string;

    const canManage = useGlobalPermission('manage_testcase_templates');  // what the API checks

    const { data: template, isLoading, isError: loadFailed, error: loadError, refetch: refetchRecord } = useTestCaseTemplate(templateId);
    const createTemplate = useCreateTestCaseTemplate();
    const updateTemplate = useUpdateTestCaseTemplate();
    const submitTemplate = useSubmitTestCaseTemplate();
    const reviewed = useTemplateWorkflow().require_review.testcase;
    const { duplicate, isPending: duplicating } = useTemplateDuplicate();

    const isOwner = !!template && template.created_by === user?.id;
    const isDraft = template?.status === 'DRAFT';
    const isSubmitted = template?.status === 'SUBMITTED';
    const isPublished = template?.status === 'PUBLISHED';
    const allowedToEdit = isNew
        || (isDraft && (isOwner || canManage))
        || (isPublished && canManage);
    // canManage reads false until the permissions load: wait for them (and
    // the user, for isOwner) before deciding, or the refusal flashes.
    const { isPending: permsPending } = useGlobalPermissions();
    const permsReady = !!user && !permsPending;

    const [title, setTitle] = useState('');
    const [category, setCategory] = useState('');
    const { data: configuredCategories = [] } = useConfigurableTypes('testcase');
    const categorySelect = typeSelectOptions(configuredCategories.map((t) => t.name), category);
    const [description, setDescription] = useState('');
    const [steps, setSteps] = useState('');
    const [expectedResult, setExpectedResult] = useState('');
    const [internalNotes, setInternalNotes] = useState('');
    const [attackTechniqueIds, setAttackTechniqueIds] = useState<string[]>([]);
    // Draft with AI: the saved template is loaded server-side by its id; the
    // form's values go along too (unsaved edits, or a new template).
    // Insert variable puts {{ … }} into the field last focused.
    const variables = useVariableInsertion('description');
    const draftTarget = (field: string, label: string): AiDraftTarget => {
        const recordContext: Record<string, string> = { Title: title, Category: category, Description: description, Steps: steps, 'Expected result': expectedResult };
        delete recordContext[label];
        return { resourceType: 'testcase_template', field, resourceId: templateId, recordContext };
    };
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const [initialSnapshot, setInitialSnapshot] = useState(() => JSON.stringify({
        title: '', category: '', description: '', steps: '', expectedResult: '', internalNotes: '',
        attackTechniqueIds: [] as string[],
    }));

    const currentSnapshot = JSON.stringify({ title, category, description, steps, expectedResult, internalNotes, attackTechniqueIds });
    // Refetches (focus, invalidation) reseed only while nothing is edited.
    useFormFromQuery(template, (template) => {
        setTitle(template.title);
        setCategory(template.category || '');
        setDescription(template.description || '');
        setSteps(template.steps || '');
        setExpectedResult(template.expected_result || '');
        setInternalNotes(template.internal_notes || '');
        setAttackTechniqueIds(template.attack_technique_ids || []);
        setInitialSnapshot(JSON.stringify({
            title: template.title,
            category: template.category || '',
            description: template.description || '',
            steps: template.steps || '',
            expectedResult: template.expected_result || '',
            internalNotes: template.internal_notes || '',
            attackTechniqueIds: template.attack_technique_ids || [],
        }));
    }, { key: template?.id, isDirty: currentSnapshot !== initialSnapshot });
    const isDirty = allowedToEdit && currentSnapshot !== initialSnapshot;
    const backPath = '/templates?tab=testcases';
    const { navigateWithGuard } = useNavigationGuard(isDirty, confirm);

    // Submitting is the creator's (backend: creator only), from a draft.
    const canSubmit = isNew || (isDraft && isOwner);
    const submitLabel = reviewed ? 'Submit for review' : 'Publish';
    /** Submit a saved draft, then back to the library (the draft stays saved if it fails). */
    const submitSaved = async (id: string) => {
        try {
            await submitTemplate.mutateAsync({ id });
            toast.success(reviewed ? 'Submitted for review' : 'Published');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Saved, but failed to submit'));
        }
        router.push('/templates?tab=testcases');
    };
    /** A DRAFT copy of the saved template, opened here (unsaved edits aren't copied). */
    const handleDuplicate = async () => {
        if (!template) return;
        if (isDirty && !(await confirm({
            title: 'Duplicate the saved version?',
            description: 'The copy is made from the last saved version; your unsaved changes here are discarded.',
            confirmLabel: 'Duplicate',
            variant: 'warning',
        }))) return;
        await duplicate({ kind: 'testcase', record: template });
    };

    /** Save; `andSubmit` then submits the draft (publishes when review is off). */
    const handleSave = async (andSubmit = false) => {
        if (!title.trim()) {
            toast.error('Title is required');
            return;
        }
        if (!category.trim()) {
            toast.error('Category is required');
            return;
        }
        if (!description.trim()) {
            toast.error('Description is required');
            return;
        }

        const data = {
            title: title.trim(),
            category: category.trim(),
            description: description.trim(),
            // Emptied optional fields are null so an edit clears them.
            steps: steps.trim() || null,
            expected_result: expectedResult.trim() || null,
            internal_notes: internalNotes.trim() || null,
            attack_technique_ids: attackTechniqueIds,
        };

        try {
            let savedId = templateId!;
            if (isNew) {
                savedId = (await createTemplate.mutateAsync(data)).id;
                toast.success('Test case template created');
            } else {
                await updateTemplate.mutateAsync({ id: templateId!, ...data });
                toast.success('Test case template updated');
            }
            if (andSubmit) {
                await submitSaved(savedId);
                return;
            }
            router.push('/templates?tab=testcases');
        } catch (err) {
            const message = apiErrorMessage(err, `Failed to ${isNew ? 'create' : 'update'} template`);
            toast.error(message);
        }
    };

    // Others with this template open in the editor (presence only; not co-edited).
    const otherEditors = useEditPresence('testcase_template', templateId, { enabled: !!template && allowedToEdit });

    // A failed load must not fall through to an empty form (Save would
    // overwrite the template with it).
    if (!isNew && loadFailed) {
        return (
            <DashboardLayout>
                <QueryError title="Couldn't load this template" error={loadError} onRetry={() => { void refetchRecord(); }}
                    action={<Button variant="outline" size="sm" onClick={() => router.push('/templates?tab=testcases')}>Back to templates</Button>} />
            </DashboardLayout>
        );
    }

    if (!isNew && !isLoading && permsReady && !allowedToEdit) {
        return (
            <DashboardLayout>
                {isSubmitted ? (
                    <div className="flex items-center justify-center min-h-[400px] text-slate-400 text-center px-4">
                        This template is locked while it&apos;s pending review. Withdraw the submission (or have a reviewer reject it) before editing.
                    </div>
                ) : (
                    <AccessDenied
                        message="You don't have permission to edit this template."
                        backPath="/templates?tab=testcases"
                    />
                )}
            </DashboardLayout>
        );
    }

    if (!isNew && (isLoading || !permsReady)) {
        return (
            <DashboardLayout>
                <div className="flex items-center justify-center min-h-[400px]">
                    <Spinner size="xl" className="text-primary" />
                </div>
            </DashboardLayout>
        );
    }

    const isPending = createTemplate.isPending || updateTemplate.isPending;

    return (
        <DashboardLayout>
          <div className="flex flex-col min-h-full">
            {/* ── Sticky page header ── */}
            <div className="sticky top-0 z-20 bg-slate-950/90 backdrop-blur-md border-b border-slate-800/50">
                <div className="flex items-center justify-between px-6 pt-5 pb-4">
                    <div className="flex items-center gap-4">
                        <Button aria-label="Back"
                            variant="ghost"
                            size="icon"
                            onClick={() => navigateWithGuard(backPath)}
                            className="text-slate-400 hover:text-white hover:bg-slate-800"
                        >
                            <ArrowLeft className="h-5 w-5" />
                        </Button>
                        <div>
                            <h1 className="text-2xl font-bold text-white tracking-tight flex items-center gap-2">
                                <ClipboardList className="h-6 w-6 text-cyan-400" />
                                {isNew ? 'New Test Case Template' : 'Edit Test Case Template'}
                            </h1>
                            {!isNew && template && (
                                <p className="text-slate-400 text-sm mt-0.5 truncate flex items-center gap-2">
                                    <span className="truncate">{template.title}</span>
                                    <TemplateStatusBadge status={template.status} />
                                </p>
                            )}
                        </div>
                    </div>
                    {!isNew && template && (
                        <div className="flex items-center gap-2">
                            <Button variant="outline" size="sm" className="gap-2 border-slate-700" disabled={duplicating} onClick={handleDuplicate}>
                                <Copy className="h-4 w-4" /> Duplicate
                            </Button>
                            {canSubmit && !isDirty && (
                                <Button size="sm" className="gap-2" disabled={submitTemplate.isPending} onClick={() => submitSaved(template.id)}>
                                    <Send className="h-4 w-4" /> {submitLabel}
                                </Button>
                            )}
                        </div>
                    )}
                </div>
            </div>

            <div className="p-6 space-y-6 w-full max-w-5xl mx-auto flex-1">
                <EditLockBanner otherEditors={otherEditors} className="" />
                <ReviewerFeedbackBanner status={template?.status} note={template?.review_note} />
                <TemplateVariablesBar
                    fields={{ title, description, steps, expected_result: expectedResult }}
                    onInsert={variables.insert}
                />
                {/* Form */}
                <div className="space-y-6">
                    <Card className="border-slate-800 bg-slate-900/50">
                        <CardContent className="p-6 space-y-4">
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                <div className="space-y-2">
                                    <Label htmlFor="title">Title *</Label>
                                    <Input
                                        id="title"
                                        value={title}
                                        onChange={e => setTitle(e.target.value)}
                                        {...variables.inputProps('title', title, setTitle)}
                                        placeholder="e.g. Check for Default Credentials"
                                        className="bg-slate-800/50 border-slate-700"
                                    />
                                </div>
                                <div className="space-y-2">
                                    <Label>Category *</Label>
                                    <Select value={categorySelect.value} onValueChange={setCategory}>
                                        <SelectTrigger className="bg-slate-800/50 border-slate-700">
                                            <SelectValue placeholder="Select a category" />
                                        </SelectTrigger>
                                        <SelectContent className="bg-slate-900 border-slate-800">
                                            {categorySelect.options.map((name) => (
                                                <SelectItem key={name} value={name}>{name}</SelectItem>
                                            ))}
                                        </SelectContent>
                                    </Select>
                                </div>
                            </div>
                        </CardContent>
                    </Card>

                    <Card className="border-slate-800 bg-slate-900/50">
                        <CardContent className="p-6 space-y-2">
                            <Label>Description *</Label>
                            <MarkdownEditor
                                imageScope="library"
                                value={description}
                                onChange={setDescription}
                                {...variables.editorProps('description')}
                                placeholder="What this test case verifies…"
                                minHeight="200px"
                                fieldContext={{ resourceType: 'testcase template', fieldName: 'Description', draft: draftTarget('description', 'Description') }}
                            />
                        </CardContent>
                    </Card>

                    <Card className="border-slate-800 bg-slate-900/50">
                        <CardContent className="p-6 space-y-2">
                            <Label>Steps</Label>
                            <MarkdownEditor
                                imageScope="library"
                                value={steps}
                                onChange={setSteps}
                                {...variables.editorProps('steps')}
                                placeholder="Step-by-step test procedure…"
                                minHeight="200px"
                                fieldContext={{ resourceType: 'testcase template', fieldName: 'Steps', draft: draftTarget('steps', 'Steps') }}
                            />
                        </CardContent>
                    </Card>

                    <Card className="border-slate-800 bg-slate-900/50">
                        <CardContent className="p-6 space-y-2">
                            <Label>Expected Result</Label>
                            <MarkdownEditor
                                imageScope="library"
                                value={expectedResult}
                                onChange={setExpectedResult}
                                {...variables.editorProps('expected_result')}
                                placeholder="What should happen if the test passes…"
                                minHeight="150px"
                                fieldContext={{ resourceType: 'testcase template', fieldName: 'Expected Result', draft: draftTarget('expected_result', 'Expected result') }}
                            />
                        </CardContent>
                    </Card>

                    <InternalNotesCard value={internalNotes} onChange={setInternalNotes} noun="test case" />

                    <Card className="border-slate-800 bg-slate-900/50">
                        <CardContent className="p-6 space-y-2">
                            <Label>ATT&amp;CK Techniques</Label>
                            <p className="text-xs text-slate-500">
                                MITRE ATT&amp;CK techniques exercised by this test case — applied to the test case when the template is used.
                            </p>
                            <TechniquePicker
                                value={attackTechniqueIds}
                                onChange={setAttackTechniqueIds}
                            />
                        </CardContent>
                    </Card>
                </div>
            </div>
            {/* ── Save bar — only when dirty, pinned to the bottom (like edit-finding) ── */}
            <div className={cn(
                'sticky bottom-0 z-30 border-t transition-all duration-200',
                isDirty
                    ? 'border-blue-500/30 bg-slate-950/95 backdrop-blur-md'
                    : 'h-0 overflow-hidden border-transparent opacity-0 pointer-events-none'
            )}>
                <div className="px-6 py-3 flex items-center justify-between gap-4 w-full max-w-5xl mx-auto">
                    <UnsavedBadge />
                    <div className="flex items-center gap-2">
                        <Button variant="ghost" size="sm" onClick={() => navigateWithGuard(backPath)} className="text-slate-400 hover:text-white">
                            Discard
                        </Button>
                        {canSubmit && (
                            <Button onClick={() => handleSave(true)} disabled={isPending || submitTemplate.isPending} size="sm" variant="outline" className="gap-2 border-slate-700">
                                <Send className="h-4 w-4" />
                                {isNew ? 'Create' : 'Save'} and {reviewed ? 'submit' : 'publish'}
                            </Button>
                        )}
                        <Button onClick={() => handleSave()} disabled={isPending} size="sm" className="gap-2">
                            {isPending ? <Spinner /> : <Save className="h-4 w-4" />}
                            {isNew ? 'Create Template' : 'Save Changes'}
                        </Button>
                    </div>
                </div>
            </div>
          </div>
            <ConfirmDialog />
        </DashboardLayout>
    );
}
