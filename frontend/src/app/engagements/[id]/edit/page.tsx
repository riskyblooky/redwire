/**
 * engagements/[id]/edit/page.tsx — Edit Engagement Page
 *
 * Layout:
 *  - Sticky header (title + unsaved indicator) and underline tab bar
 *    (Details / Timeline / Team / Skills)
 *  - Normal-flow tab content (scrolls with the page)
 *  - Sticky bottom save bar while anything is unsaved
 *
 * Details, Timeline and Skills are three drafts (value + dirty + save +
 * reset); one bar saves whichever are dirty and Discard resets them in
 * place. Team changes save from their dialog. The editors are shared with
 * engagements/new (components/engagements/engagement-editors.tsx).
 */
'use client';

import { RecordUnavailable } from '@/components/ui/record-unavailable';
import { EngagementWriteGate } from '@/components/auth/engagement-write-gate';
import { useEffect, useState, useMemo } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useParams } from '@/lib/hooks/use-params';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Input } from '@/components/ui/input';
import {
    Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import { Checkbox } from '@/components/ui/checkbox';
import { canTransition, ENGAGEMENT_STATUSES } from '@/lib/engagement-status';
import { useEffectiveScoringPolicy } from '@/lib/hooks/use-scoring';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { ArrowLeft, Save, Users, Shield, Radar, CalendarRange, FileText } from 'lucide-react';
import {
    useEngagement, useUpdateEngagement, useUpdateEngagementPhases,
    useGenerateEngagementPhases,
} from '@/lib/hooks/use-engagements';
import type { Engagement } from '@/lib/hooks/use-engagements';
import { useMarkingProfiles } from '@/lib/hooks/use-marking-profiles';
import { ClassificationPicker } from '@/components/marking/classification-picker';
import { useClients } from '@/lib/hooks/use-clients';
import { useEngagementTypes } from '@/lib/hooks/use-engagement-types';
import { TeamManagementDialog } from '@/components/engagements/team-management-dialog';
import {
    ENGAGEMENT_TAB_CLASS as tabBase, EngagementDetailsFields, PhaseTimelineEditor, RequiredSkillsEditor,
    SectionDivider, usePhaseDraft, useSkillsDraft,
} from '@/components/engagements/engagement-editors';
import { UserAvatar } from '@/components/ui/user-avatar';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { typeSelectOptions } from '@/lib/type-style';
import { useGlobalPermission, usePermission } from '@/lib/hooks/use-permissions';
import { useAuthStore } from '@/stores/auth-store';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useNavigationGuard } from '@/lib/hooks/use-navigation-guard';
import { apiErrorMessage } from '@/lib/api';
import { useFormFromQuery } from '@/lib/hooks/use-form-from-query';
import { Spinner } from '@/components/ui/spinner';
import { UnsavedBadge } from '@/components/ui/unsaved-badge';

const EMPTY_DETAILS = {
    name: '', client_name: '', client_id: '', description: '',
    // NOTE: keep raw value — do NOT toUpperCase, must match API type.name
    engagement_type: '',
    status: 'PLANNING',
    start_date: '', end_date: '', scope: '', objectives: '',
    marking_profile_id: '', default_classification_level: '',
    default_classification_suffix: '', ceiling_classification_level: '',
    tag_ids: [] as string[],
    custom_fields: {} as Record<string, unknown>,
    allowed_score_models: [] as string[],   // [] = inherit site policy / all
    default_score_model: '' as string,
    report_reference: '',
};
type Details = typeof EMPTY_DETAILS;

// A stored engagement_type that matches a configured type under typeKey
// (RED_TEAM vs "Red Team") selects it; an unknown one is kept.
function normalizeType(raw: string, types: { name: string }[]) {
    return typeSelectOptions(types.map(t => t.name), raw).value;
}

function detailsOf(e: Engagement, types: { name: string }[]): Details {
    return {
        name:            e.name || '',
        client_name:     e.client_name || '',
        client_id:       e.client_id || '',
        description:     e.description || '',
        engagement_type: normalizeType((e.engagement_type as string) || '', types),
        status:          (e.status as string)?.toUpperCase().trim() || 'PLANNING',
        start_date:      e.start_date ? e.start_date.split('T')[0] : '',
        end_date:        e.end_date   ? e.end_date.split('T')[0]   : '',
        scope:           e.scope      || '',
        objectives:      e.objectives || '',
        marking_profile_id:            e.marking_profile_id || '',
        default_classification_level:  e.default_classification_level || '',
        default_classification_suffix: e.default_classification_suffix || '',
        ceiling_classification_level:  e.ceiling_classification_level || '',
        tag_ids:                       (e.tags || []).map(t => t.id),
        custom_fields:                 (e.custom_fields as Record<string, unknown>) || {},
        allowed_score_models:          e.allowed_score_models || [],
        default_score_model:           e.default_score_model || '',
        report_reference:              e.report_reference || '',
    };
}

const dirtyDot = <span className="w-1.5 h-1.5 rounded-full bg-amber-400" />;

// ══════════════════════════════════════════════════════════════════
export default function EditEngagementPage({ params }: { params: Promise<{ id: string }> }) {
    const { id } = useParams(params);
    const router = useRouter();
    const searchParams = useSearchParams();
    const fromPlanning = searchParams?.get('from') === 'planning';
    const returnUrl = fromPlanning ? '/planning' : `/engagements/${id}`;

    const { data: engagement, isLoading, error: engagementError } = useEngagement(id);
    const updateEngagement  = useUpdateEngagement();
    const updatePhases      = useUpdateEngagementPhases();
    const generatePhases    = useGenerateEngagementPhases();
    const { data: clients = [] }         = useClients();
    // Memoised: a `= []` default is a new array every render while the query
    // is pending, which re-ran the populate effect on each render.
    const { data: engagementTypesData } = useEngagementTypes();
    const engagementTypes = useMemo(() => engagementTypesData ?? [], [engagementTypesData]);
    const canManageMembers = usePermission(id, 'engagement_manage_members');
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // ── Drafts ────────────────────────────────────────────────────
    const [formData, setFormData] = useState<Details>(EMPTY_DETAILS);
    const [detailsDirty, setDetailsDirty] = useState(false);
    const phases = usePhaseDraft(engagement, (updates) => updatePhases.mutateAsync({ engagementId: id, phases: updates }));
    const skills = useSkillsDraft(id);
    const [saving, setSaving] = useState(false);

    // The engagement can only narrow the site policy, so offer just the models
    // enabled site-wide. While the site forces one model the engagement
    // settings have no effect; they're kept (not sent) for when it's lifted.
    const { data: siteScoringPolicy } = useEffectiveScoringPolicy(undefined);
    const siteScoringLocked = !!siteScoringPolicy?.locked;
    const siteScoringModels = siteScoringPolicy?.allowed ?? [];
    // Holders of override_engagement_workflow may make any status change;
    // others follow the workflow.
    const bypassStatusRules = useGlobalPermission('override_engagement_workflow');
    // Same rule as the API: manage_clients, or a role that writes every
    // engagement (team leads hold no global permissions of their own).
    const writesEveryEngagement = !!useAuthStore(s => s.user?.writes_every_engagement);
    const canMoveClient = useGlobalPermission('manage_clients') || writesEveryEngagement;
    const [isTeamDialogOpen, setIsTeamDialogOpen] = useState(false);
    const { data: markingProfiles = [] } = useMarkingProfiles();
    const activeMarkingProfile = markingProfiles.find(p => p.id === formData.marking_profile_id);

    const hasUnsaved = detailsDirty || phases.dirty || skills.dirty;
    const { navigateWithGuard } = useNavigationGuard(hasUnsaved, confirm);

    // Populate Details from the engagement: first load, a different
    // engagement, or any refetch while Details is clean (Team / Phases saves
    // refetch it, and must not wipe unsaved Details). Types that load later
    // are handled by the re-normalize effect below.
    useFormFromQuery(engagement, (e) => {
        setFormData(detailsOf(e, engagementTypes));
        setDetailsDirty(false);
    }, { key: engagement?.id, isDirty: detailsDirty });

    // Re-normalize type when types load AFTER engagement (async race)
    useEffect(() => {
        if (engagement && engagementTypes.length > 0) {
            const raw = (engagement.engagement_type as string) || '';
            // Only the untouched stored value; never a type the user picked.
            setFormData(prev => prev.engagement_type === raw
                ? { ...prev, engagement_type: normalizeType(raw, engagementTypes) }
                : prev);
        }
    }, [engagementTypes]); // eslint-disable-line react-hooks/exhaustive-deps

    if (isLoading) {
        return (
            <DashboardLayout>
                <div className="flex items-center justify-center min-h-[400px]">
                    <Spinner size="xl" className="text-primary" />
                </div>
            </DashboardLayout>
        );
    }

    if (!engagement) {
        return <RecordUnavailable error={engagementError} noun="Engagement" backPath="/engagements" />;
    }

    const patchDetails = (patch: Partial<Details>) => {
        setFormData(prev => ({ ...prev, ...patch }));
        setDetailsDirty(true);
    };
    const handleChange = <K extends keyof Details>(field: K, value: Details[K]) => patchDetails({ [field]: value } as Partial<Details>);

    // Scoring fields for the save payload. Omitted (left unchanged) while the
    // site policy is loading or locked; otherwise only site-enabled ids are sent.
    const scoringPolicyPayload = () => {
        if (!siteScoringPolicy || siteScoringLocked) return {};
        const ids = new Set(siteScoringModels.map((m) => m.id));
        const allowed = formData.allowed_score_models.filter((id) => ids.has(id));
        const def = formData.default_score_model;
        return {
            allowed_score_models: allowed.length ? allowed : null,
            default_score_model: def && ids.has(def) && (!allowed.length || allowed.includes(def)) ? def : null,
        };
    };

    const saveDetails = async () => {
        const { allowed_score_models: _a, default_score_model: _d, ...details } = formData;
        await updateEngagement.mutateAsync({
            id,
            ...details,
            // Cleared optional fields go as null (undefined = unchanged).
            // start_date is required, so an empty one is left as it was.
            client_id:  formData.client_id  || null,
            start_date: formData.start_date ? `${formData.start_date}T00:00:00` : undefined,
            end_date:   formData.end_date   ? `${formData.end_date}T23:59:59`   : null,
            marking_profile_id:            formData.marking_profile_id || null,
            default_classification_level:  formData.default_classification_level || null,
            default_classification_suffix: formData.default_classification_suffix || null,
            ceiling_classification_level:  formData.ceiling_classification_level || null,
            report_reference:              formData.report_reference.trim() || null,
            ...scoringPolicyPayload(),
        });
        setDetailsDirty(false);
    };

    const parts = [
        { label: 'Details',  dirty: detailsDirty, save: saveDetails,  reset: () => { setFormData(detailsOf(engagement, engagementTypes)); setDetailsDirty(false); } },
        { label: 'Timeline', dirty: phases.dirty, save: phases.save, reset: phases.reset },
        { label: 'Skills',   dirty: skills.dirty, save: skills.save, reset: skills.reset },
    ];
    const dirtyParts = parts.filter(p => p.dirty);

    /** True when everything dirty was saved (or nothing was). Each part saves
     *  independently and clears its own flag, so a retry after a partial
     *  failure resends only what failed. */
    const handleSaveAll = async (): Promise<boolean> => {
        // No <form> here and the Details tab may not be mounted, so the
        // inputs' `required` never fires: check before saving anything.
        if (detailsDirty && (!formData.name?.trim() || !formData.start_date)) {
            toast.error('Name and start date are required');
            return false;
        }
        if (dirtyParts.length === 0) return true;
        setSaving(true);
        const results = await Promise.allSettled(dirtyParts.map(p => p.save()));
        setSaving(false);
        const failed = results.flatMap((r, i) => r.status === 'rejected'
            ? [`${dirtyParts[i].label}: ${apiErrorMessage(r.reason, 'save failed')}`] : []);
        if (failed.length) {
            toast.error(`Not saved. ${failed.join(' · ')}`);
            return false;
        }
        toast.success('Changes saved');
        return true;
    };

    const handleSaveAndBack = async () => {
        // Leave only if the save worked; otherwise stay with the work intact.
        if (await handleSaveAll()) router.push(returnUrl);
    };

    // Discard resets the drafts to the saved engagement and stays here.
    const handleDiscard = async () => {
        const ok = await confirm({
            title: 'Discard changes?',
            description: `Unsaved ${dirtyParts.map(p => p.label).join(' + ')} changes will be lost.`,
            variant: 'destructive',
            confirmLabel: 'Discard',
        });
        if (ok === true) dirtyParts.forEach(p => p.reset());
    };

    const handleGeneratePhases = async () => {
        try {
            await generatePhases.mutateAsync(engagement.id);
            toast.success('Phases generated');
        } catch (error: unknown) {
            toast.error(apiErrorMessage(error, 'Failed to generate phases'));
        }
    };

    const statusOptions = ENGAGEMENT_STATUSES.map(s => ({
        ...s, disabled: !bypassStatusRules && !canTransition(engagement.status, s.value),
    }));

    // Waits for the caller's permissions instead of bouncing while they
    // load (the old effect toasted "no permission" and redirected then).
    return (
        <EngagementWriteGate engagementId={id} permission="engagement_edit"
            action="edit this engagement" backPath={`/engagements/${id}`}>
        <DashboardLayout>
        <div className="flex flex-col min-h-full">
        <Tabs defaultValue="details" className="flex flex-col flex-1">
            {/* ── Sticky: page header + tab list ONLY ── */}
            <div className="sticky top-0 z-20 bg-slate-950/90 backdrop-blur-md border-b border-slate-800/50">
                <div className="flex items-center gap-4 px-6 pt-5 pb-3 max-w-7xl">
                    <Button aria-label="Back"
                        variant="ghost" size="icon"
                        onClick={() => navigateWithGuard(returnUrl)}
                        className="text-slate-400 hover:text-white hover:bg-slate-800 shrink-0"
                    >
                        <ArrowLeft className="h-5 w-5" />
                    </Button>
                    <div className="min-w-0 flex-1">
                        <h1 className="text-2xl font-bold text-white tracking-tight">Edit Engagement</h1>
                        <p className="text-slate-400 text-sm mt-0.5 truncate">{engagement.name}</p>
                    </div>
                    {hasUnsaved && (
                        <UnsavedBadge size="xs" />
                    )}
                </div>
                <TabsList className="flex w-full justify-start bg-transparent border-0 rounded-none p-0 h-auto px-6 gap-0">
                    <TabsTrigger value="details" className={cn(tabBase, 'data-[state=active]:text-primary data-[state=active]:border-primary')}>
                        <FileText className="h-4 w-4" /> Details {detailsDirty && dirtyDot}
                    </TabsTrigger>
                    <TabsTrigger value="timeline" className={cn(tabBase, 'data-[state=active]:text-teal-400 data-[state=active]:border-teal-400')}>
                        <CalendarRange className="h-4 w-4" /> Timeline {phases.dirty && dirtyDot}
                    </TabsTrigger>
                    <TabsTrigger value="team" className={cn(tabBase, 'data-[state=active]:text-indigo-400 data-[state=active]:border-indigo-400')}>
                        <Users className="h-4 w-4" /> Team
                    </TabsTrigger>
                    <TabsTrigger value="skills" className={cn(tabBase, 'data-[state=active]:text-pink-400 data-[state=active]:border-pink-400')}>
                        <Radar className="h-4 w-4" /> Skills {skills.dirty && dirtyDot}
                    </TabsTrigger>
                </TabsList>
            </div>

            {/* ═══ Tab content — normal flow, scrolls naturally ═══ */}
            <div className="px-6 py-6 pb-24 max-w-7xl flex-1">

                        {/* ── DETAILS ── */}
                        <TabsContent value="details">
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardContent className="pt-6 space-y-6">
                                    <EngagementDetailsFields
                                        value={formData} onChange={patchDetails}
                                        clients={clients} engagementTypes={engagementTypes}
                                        statusLabel="Status" statusOptions={statusOptions}
                                        engagementId={id} clientLocked={!canMoveClient}
                                    />

                                    <SectionDivider label="Reports" />
                                    <div className="space-y-1.5">
                                        <Label htmlFor="engagement-report-reference" className="text-slate-300">Report reference</Label>
                                        <Input id="engagement-report-reference" value={formData.report_reference} maxLength={120}
                                            onChange={e => handleChange('report_reference', e.target.value)}
                                            placeholder="e.g. RT-2026-014" className="bg-slate-950/50 border-slate-800 text-white max-w-sm" />
                                        <p className="text-xs text-slate-500">
                                            Prefills the report generator&apos;s reference until a report of this engagement sets one. Each report keeps its own reference and version.
                                        </p>
                                    </div>

                                    <SectionDivider label="Classification Marking" />
                                    <div className="space-y-4">
                                        <p className="text-xs text-slate-500">
                                            Portion-marking policy for generated reports. The <span className="text-slate-400">default</span> is
                                            inherited by any unmarked item; the <span className="text-slate-400">ceiling</span> caps the level any
                                            item may be set to. The page banner is computed from the highest mark present.
                                        </p>
                                        <div className="space-y-1.5">
                                            <Label className="text-slate-300">Marking profile</Label>
                                            <Select
                                                value={formData.marking_profile_id || '_none'}
                                                onValueChange={v => handleChange('marking_profile_id', v === '_none' ? '' : v)}
                                            >
                                                <SelectTrigger className="bg-slate-950/50 border-slate-800 text-white">
                                                    <SelectValue placeholder="No marking" />
                                                </SelectTrigger>
                                                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                                    <SelectItem value="_none">No marking</SelectItem>
                                                    {markingProfiles.map(p => (
                                                        <SelectItem key={p.id} value={p.id}>{p.name}{p.is_builtin ? ' (built-in)' : ''}</SelectItem>
                                                    ))}
                                                </SelectContent>
                                            </Select>
                                        </div>
                                        {activeMarkingProfile && (
                                            <>
                                                <div className="space-y-1.5">
                                                    <Label className="text-slate-300">Default classification</Label>
                                                    <ClassificationPicker
                                                        levels={activeMarkingProfile.levels}
                                                        level={formData.default_classification_level || null}
                                                        suffix={formData.default_classification_suffix || null}
                                                        inheritLabel="None (no marking)"
                                                        onChange={(lvl, suf) => {
                                                            handleChange('default_classification_level', lvl || '');
                                                            handleChange('default_classification_suffix', suf || '');
                                                        }}
                                                    />
                                                </div>
                                                <div className="space-y-1.5">
                                                    <Label className="text-slate-300">Ceiling (max any item may be marked)</Label>
                                                    <ClassificationPicker
                                                        levels={activeMarkingProfile.levels}
                                                        level={formData.ceiling_classification_level || null}
                                                        showSuffix={false}
                                                        inheritLabel="No ceiling"
                                                        onChange={(lvl) => handleChange('ceiling_classification_level', lvl || '')}
                                                    />
                                                </div>
                                            </>
                                        )}
                                    </div>

                                    <SectionDivider label="Scoring policy" />
                                    <div className="space-y-4">
                                        {siteScoringLocked && (
                                            <div className="rounded-lg border border-amber-700/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-300">
                                                An administrator has locked scoring site-wide to {siteScoringModels[0]?.label ?? 'one model'}.
                                                Every finding uses it, so these engagement settings are disabled until the lock is lifted.
                                            </div>
                                        )}
                                        <div className="space-y-2">
                                            <Label className="text-slate-300">Allowed scoring models</Label>
                                            <p className="text-xs text-slate-500">
                                                Leave all unchecked to inherit the site policy. Check some to restrict this
                                                engagement; check exactly one to lock it to that model.
                                            </p>
                                            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                                                {siteScoringModels.map((m) => {
                                                    const checked = formData.allowed_score_models.includes(m.id);
                                                    return (
                                                        <label key={m.id} className={cn('flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950/50 px-3 py-2', siteScoringLocked ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer hover:bg-slate-800/40')}>
                                                            <Checkbox
                                                                checked={checked}
                                                                disabled={siteScoringLocked}
                                                                onCheckedChange={() => {
                                                                    const set = new Set(formData.allowed_score_models);
                                                                    if (set.has(m.id)) set.delete(m.id); else set.add(m.id);
                                                                    handleChange('allowed_score_models', [...set]);
                                                                }}
                                                            />
                                                            <span className="text-sm text-slate-200">{m.label}</span>
                                                        </label>
                                                    );
                                                })}
                                            </div>
                                        </div>
                                        <div className="space-y-1.5 max-w-xs">
                                            <Label className="text-slate-300">Default model for new findings</Label>
                                            <Select
                                                disabled={siteScoringLocked}
                                                value={siteScoringModels.some((m) => m.id === formData.default_score_model) ? formData.default_score_model : '__inherit__'}
                                                onValueChange={(v) => handleChange('default_score_model', v === '__inherit__' ? '' : v)}
                                            >
                                                <SelectTrigger className="bg-slate-950/50 border-slate-800 h-9 text-sm"><SelectValue /></SelectTrigger>
                                                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                                    <SelectItem value="__inherit__">Inherit site default</SelectItem>
                                                    {(formData.allowed_score_models.length
                                                        ? siteScoringModels.filter((m) => formData.allowed_score_models.includes(m.id))
                                                        : siteScoringModels
                                                    ).map((m) => (
                                                        <SelectItem key={m.id} value={m.id}>{m.label}</SelectItem>
                                                    ))}
                                                </SelectContent>
                                            </Select>
                                        </div>
                                    </div>
                                </CardContent>
                            </Card>
                        </TabsContent>

                        {/* ── TIMELINE ── */}
                        <TabsContent value="timeline">
                            <PhaseTimelineEditor engagement={engagement} dates={phases.dates} onChange={phases.set}
                                onGenerate={handleGeneratePhases} generating={generatePhases.isPending} />
                        </TabsContent>

                        {/* ── TEAM ── */}
                        <TabsContent value="team">
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader>
                                    <div className="flex items-center justify-between">
                                        <div>
                                            <CardTitle className="text-white flex items-center gap-2">
                                                <Users className="h-5 w-5 text-indigo-400" /> Team
                                            </CardTitle>
                                            <CardDescription>Operators and their roles on this engagement</CardDescription>
                                        </div>
                                        {canManageMembers && <Button type="button" variant="outline" size="sm"
                                            onClick={() => setIsTeamDialogOpen(true)}
                                            className="border-indigo-500/30 bg-indigo-500/10 text-indigo-400 hover:bg-primary/20 gap-2">
                                            <Users className="h-4 w-4" /> Manage Team
                                        </Button>}
                                    </div>
                                </CardHeader>
                                <CardContent>
                                    {engagement.assignment_details?.length > 0 ? (
                                        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
                                            {engagement.assignment_details.map((assignment, idx: number) => {
                                                const user = engagement.assigned_users?.find((u) => u.id === assignment.user_id);
                                                return (
                                                    <div key={idx} className="flex items-center gap-3 p-3 rounded-xl border border-slate-800 bg-slate-950/50 hover:border-indigo-500/30 transition-all">
                                                        <UserAvatar
                                                            user={user ? { id: user.id, username: user.username, full_name: user.full_name, profile_photo: user.profile_photo } : undefined}
                                                            userId={assignment.user_id}
                                                            username={user?.username}
                                                            className="h-9 w-9 shrink-0 ring-1 ring-indigo-500/20"
                                                        />
                                                        <div className="min-w-0">
                                                            <p className="text-sm font-semibold text-white truncate">{user?.full_name || user?.username || 'Unknown'}</p>
                                                            {assignment.role && <p className="text-[10px] uppercase font-bold text-indigo-400 tracking-wider">{assignment.role.name}</p>}
                                                        </div>
                                                    </div>
                                                );
                                            })}
                                        </div>
                                    ) : (
                                        <div className="flex flex-col items-center justify-center py-14 text-center gap-3">
                                            <Shield className="h-10 w-10 text-slate-700" />
                                            <p className="text-sm text-slate-500 italic">No team members assigned.</p>
                                            {canManageMembers && <Button type="button" variant="outline" size="sm"
                                                onClick={() => setIsTeamDialogOpen(true)}
                                                className="border-indigo-500/30 bg-indigo-500/10 text-indigo-400 hover:bg-primary/20 gap-2 mt-1">
                                                <Users className="h-4 w-4" /> Add Team Members
                                            </Button>}
                                        </div>
                                    )}
                                </CardContent>
                            </Card>
                        </TabsContent>

                        {/* ── SKILLS ── */}
                        <TabsContent value="skills">
                            <RequiredSkillsEditor levels={skills.levels} onChange={skills.set} />
                        </TabsContent>

                    </div>{/* end tab content */}

            {/* ── Sticky save bar ── */}
            <div className={cn(
                'sticky bottom-0 z-30 border-t transition-all duration-200',
                hasUnsaved
                    ? 'border-amber-500/30 bg-slate-950/95 backdrop-blur-md'
                    : 'h-0 overflow-hidden border-transparent opacity-0 pointer-events-none'
            )}>
                <div className="px-6 py-3 flex items-center justify-between gap-4 max-w-7xl">
                    <UnsavedBadge>{dirtyParts.map(p => p.label).join(' + ')} has unsaved changes</UnsavedBadge>
                    <div className="flex items-center gap-2">
                        <Button variant="ghost" size="sm" onClick={handleDiscard} disabled={saving}
                            className="text-slate-400 hover:text-white">
                            Discard
                        </Button>
                        <Button size="sm" onClick={handleSaveAll} disabled={saving}
                            className="bg-primary hover:bg-primary/90 text-white gap-2">
                            {saving ? <Spinner /> : <Save className="h-4 w-4" />}
                            Save Changes
                        </Button>
                        <Button size="sm" onClick={handleSaveAndBack} disabled={saving}
                            variant="outline" className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-2">
                            Save &amp; Close
                        </Button>
                    </div>
                </div>
            </div>

            {/* Team dialog */}
            <TeamManagementDialog
                engagement={engagement}
                open={isTeamDialogOpen}
                onOpenChange={setIsTeamDialogOpen}
            />
          <ConfirmDialog />
        </Tabs>
        </div>
        </DashboardLayout>
        </EngagementWriteGate>
    );
}
