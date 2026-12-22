/**
 * findings/[id]/edit/page.tsx — Edit Finding Page
 *
 * Tabbed edit form mirroring the create page layout (Overview, Technical,
 * Remediation, Assets). Pre-populates all fields from the existing finding
 * including previously selected assets, port mappings, and tags.
 *
 * Key differences from the create page:
 *  - Applying a template asks first (its text overwrites the fields) and
 *    offers its default severity / score / tags one by one; the save links
 *    the finding to the template (template_id).
 *  - Port selections are initialised from the finding's saved port_ids.
 *  - The engagement selector is read-only (engagement cannot be changed).
 *  - Preserves ?engagementId and ?tab query params for return navigation.
 *  - CVSS calculator modal syncs score → severity automatically.
 */
'use client';

import { RecordUnavailable } from '@/components/ui/record-unavailable';
import { useFindingStatuses } from '@/lib/hooks/use-finding-statuses';
import type { EditorChangeMeta } from '@/components/ui/tiptap-editor';
import { useParams } from '@/lib/hooks/use-params';
import { buildFindingContext } from '@/lib/ai-entity-context';

import { useState, useEffect, useRef } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Badge } from '@/components/ui/badge';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Checkbox } from '@/components/ui/checkbox';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { AnnotationSurface, type AnnotationSurfaceHandle } from '@/components/discussions/annotation-surface';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { TemplatePickerDialog } from '@/components/ui/template-picker-dialog';
import type { PickerTemplate } from '@/lib/hooks/use-template-picker';
import { FindingTemplateApplyDialog, type TemplateApplyChoice } from '@/components/templates/finding-template-apply-dialog';
import { templateDefaultChanges } from '@/lib/template-defaults';
import type { Asset } from '@/lib/types';
import {
    ArrowLeft, Save, Target, FileText, ListPlus, Terminal, Shield, BookOpen, CheckCircle2, Pencil, Calculator,
    Search, AlertTriangle,
} from 'lucide-react';
import { useFinding, useUpdateFinding, useTags } from '@/lib/hooks/use-findings';
import { useAssets } from '@/lib/hooks/use-assets';
import { cn } from '@/lib/utils';
import { Separator } from '@/components/ui/separator';
import { toast } from 'sonner';
import {
    hasTemplateTokens, resolveTemplateVariables, unresolvedSummary, type TemplateTextFields,
} from '@/lib/hooks/use-template-variables';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { typeSelectOptions } from '@/lib/type-style';
import { ScoringCalculatorModal } from '@/components/findings/scoring-calculator-modal';
import { scoreModelPolicyMessage } from '@/components/findings/score-model-policy-badge';
import { useEffectiveScoringPolicy, useScoreModelPolicyIssue } from '@/lib/hooks/use-scoring';
import { TechniquePicker } from '@/components/ui/technique-picker';
import { useCollaboration } from '@/lib/hooks/use-collaboration';
import { PresenceIndicator } from '@/components/collaboration/presence-indicator';
import { EditLockBanner } from '@/components/collaboration/edit-lock-banner';
import { VersionHistoryPanel } from '@/components/ui/version-history-panel';
import { EngagementWriteGate, ownedPermission } from '@/components/auth/engagement-write-gate';
import { useAuthStore } from '@/stores/auth-store';
import { useNavigationGuard } from '@/lib/hooks/use-navigation-guard';
import { EntityClassificationField } from '@/components/marking/entity-classification-field';
import { CustomFieldsForm } from '@/components/custom-fields/custom-fields-form';
import { useCustomFieldDefs } from '@/lib/hooks/use-custom-fields';
import { apiErrorMessage } from '@/lib/api';
import { useFormFromQuery } from '@/lib/hooks/use-form-from-query';
import { Spinner, PageLoader } from '@/components/ui/spinner';
import { UnsavedBadge } from '@/components/ui/unsaved-badge';
import { track } from '@/lib/usage-features';
import { checkable } from '@/lib/a11y';

const severities = [
    { value: 'CRITICAL', label: 'Critical', color: 'text-red-500 bg-red-500/10 border-red-500/20' },
    { value: 'HIGH', label: 'High', color: 'text-orange-500 bg-orange-500/10 border-orange-500/20' },
    { value: 'MEDIUM', label: 'Medium', color: 'text-amber-500 bg-amber-500/10 border-amber-500/20' },
    { value: 'LOW', label: 'Low', color: 'text-blue-400 bg-blue-500/10 border-blue-500/20' },
    { value: 'INFO', label: 'Info', color: 'text-slate-400 bg-slate-500/10 border-slate-500/20' },
];


export default function EditFindingPage({ params }: { params: Promise<{ id: string }> }) {
    const { id } = useParams(params);
    const statuses = useFindingStatuses();
    const router = useRouter();
    const searchParams = useSearchParams();
    const returnEngagementId = searchParams?.get('engagementId');
    const returnTab = searchParams?.get('tab') || 'findings';

    const { data: finding, isLoading: isLoadingFinding, error: findingError } = useFinding(id);
    const { data: tags = [], isLoading: isLoadingTags } = useTags('finding');
    const updateFinding = useUpdateFinding();
    // Anchored-comment surfaces, keyed by field, so we can refresh their anchors
    // once the form is actually saved (never on blur/cancel — that would rewrite
    // an anchor to match discarded text).
    const surfaceRefs = useRef<Record<string, AnnotationSurfaceHandle | null>>({});
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const { data: cfDefs = [] } = useCustomFieldDefs('finding');
    const hasCustomFields = cfDefs.length > 0;

    // Live presence — same channel as the view page, so both audiences
    // appear together. mode:'edit' tags this connection as actively
    // editing so other editors can warn each other.
    const currentUserId = useAuthStore(s => s.user?.id);
    const { activeUsers } = useCollaboration({
        resourceType: 'finding',
        resourceId: id,
        enabled: !!finding,
        mode: 'edit',
    });
    const otherEditors = activeUsers.filter(
        u => u.mode === 'edit' && u.id !== currentUserId
    );
    const hasConcurrentEditor = otherEditors.length > 0;
    const { data: findingCategories = [] } = useConfigurableTypes('finding');
    const { data: assetTypes = [] } = useConfigurableTypes('asset');
    const [templateOpen, setTemplateOpen] = useState(false);
    const [cvssCalcOpen, setCvssCalcOpen] = useState(false);
    const [scoreModelId, setScoreModelId] = useState('cvss31');
    const [isDirty, setIsDirty] = useState(false);

    const getBackPath = () => {
        const query = returnEngagementId ? `?engagementId=${returnEngagementId}&tab=${returnTab}` : '';
        return `/findings/${id}${query}`;
    };

    const { navigateWithGuard } = useNavigationGuard(isDirty, confirm);

    const [formData, setFormData] = useState({
        title: '',
        engagement_id: '',
        category: '',
        severity: 'MEDIUM',
        status: 'OPEN',
        description: '',
        impact: '',
        technical_details: '',
        steps_to_reproduce: '',
        mitigations: '',
        fix_verification: '',
        references: '',
        cvss_score: 5.0,
        cvss_vector: '',
        score_model: '' as string,
        score_inputs: null as Record<string, unknown> | null,
        classification_level: '' as string,
        classification_suffix: '' as string,
        asset_ids: [] as string[],
        tag_ids: [] as string[],
        attack_technique_ids: [] as string[],
        custom_fields: {} as Record<string, unknown>,
    });
    const categorySelect = typeSelectOptions(findingCategories.map((t) => t.name), formData.category);
    const { data: scoringPolicy } = useEffectiveScoringPolicy(formData.engagement_id || undefined);
    const scoringModels = scoringPolicy?.allowed ?? [];
    const scoringLocked = !!scoringPolicy?.locked;
    const scoreModelLabel = scoringModels.find((m) => m.id === scoreModelId)?.label ?? 'Score';
    // Clamp the picker to the allowed set, also after the finding loads with a
    // model the policy has since dropped (the stored score stays until rescored).
    useEffect(() => {
        if (scoringPolicy) {
            setScoreModelId((cur) => scoringPolicy.allowed.some((m) => m.id === cur) ? cur : scoringPolicy.default);
        }
    }, [scoringPolicy, scoreModelId]);
    const scorePolicyIssue = useScoreModelPolicyIssue(finding && {
        engagement_id: formData.engagement_id || finding.engagement_id,
        score_model: formData.score_model,
        cvss_score: Number(formData.cvss_score) || 0,
        cvss_vector: formData.cvss_vector,
    });
    const storedModelId = formData.score_model || 'cvss31';

    const { data: assets = [] } = useAssets(formData.engagement_id);
    const [selectedPortIds, setSelectedPortIds] = useState<Map<string, Set<string>>>(new Map());
    const [assetSearch, setAssetSearch] = useState('');

    const filteredAssets = (() => {
        if (!assetSearch.trim()) {
            return [...assets].sort((a, b) => {
                const aS = formData.asset_ids.includes(a.id) ? 0 : 1;
                const bS = formData.asset_ids.includes(b.id) ? 0 : 1;
                return aS - bS;
            });
        }
        const q = assetSearch.toLowerCase();
        const scoreAsset = (asset: Asset): number => {
            const name = (asset.name || '').toLowerCase();
            const ident = (asset.identifier || '').toLowerCase();
            const type = (asset.asset_type || '').replace(/_/g, ' ').toLowerCase();
            let best = 0;
            for (const field of [name, ident]) {
                if (field === q) best = Math.max(best, 100);       // exact
                else if (field.startsWith(q)) best = Math.max(best, 75); // starts-with
                else if (field.includes(q)) best = Math.max(best, 50);   // contains
            }
            if (type === q) best = Math.max(best, 60);
            else if (type.includes(q)) best = Math.max(best, 30);
            return best;
        };
        return assets
            .map(asset => ({ asset, score: scoreAsset(asset) }))
            .filter(({ score }) => score > 0)
            .sort((a, b) => {
                const aS = formData.asset_ids.includes(a.asset.id) ? 0 : 1;
                const bS = formData.asset_ids.includes(b.asset.id) ? 0 : 1;
                if (aS !== bS) return aS - bS;
                return b.score - a.score;
            })
            .map(({ asset }) => asset);
    })();

    // The record refetches whenever anything touches it (a comment, a live
    // save, a teammate's edit); only a clean form follows the server, so
    // unsaved changes and the leave-page guard survive.
    useFormFromQuery(finding, (finding) => {
        setFormData({
            title: finding.title,
            engagement_id: finding.engagement_id,
            category: finding.category || '',
            severity: finding.severity?.toUpperCase().trim(),
            status: finding.status?.toUpperCase().trim(),
            description: finding.description,
            impact: finding.impact || '',
            technical_details: finding.technical_details || '',
            steps_to_reproduce: finding.steps_to_reproduce || '',
            mitigations: finding.mitigations || '',
            fix_verification: finding.fix_verification || '',
            references: finding.references || '',
            cvss_score: finding.cvss_score || 0,
            cvss_vector: finding.cvss_vector || '',
            score_model: finding.score_model || '',
            score_inputs: finding.score_inputs || null,
            classification_level: finding.classification_level || '',
            classification_suffix: finding.classification_suffix || '',
            asset_ids: finding.assets?.map((a) => a.id) || [],
            tag_ids: finding.tags?.map((t) => t.id) || [],
            attack_technique_ids: finding.attack_technique_ids || [],
            custom_fields: (finding.custom_fields as Record<string, unknown>) || {},
        });
        if (finding.score_model) setScoreModelId(finding.score_model);
        // Initialize port selections from finding response
        if (finding.assets) {
            const portMap = new Map<string, Set<string>>();
            for (const asset of finding.assets) {
                if (asset.port_ids && asset.port_ids.length > 0) {
                    portMap.set(asset.id, new Set(asset.port_ids));
                }
            }
            if (portMap.size > 0) setSelectedPortIds(portMap);
        }
        setIsDirty(false);
    }, { key: finding?.id, isDirty });

    // Live text fields auto-save themselves (meta.autosaved) — only other
    // edits leave the form needing Save.
    const handleChange = (field: string, value: unknown, meta?: EditorChangeMeta) => {
        setFormData(prev => ({ ...prev, [field]: value }));
        if (!meta?.autosaved) setIsDirty(true);
    };

    const toggleAsset = (assetId: string) => {
        setFormData(prev => {
            const current = [...prev.asset_ids];
            const index = current.indexOf(assetId);
            if (index > -1) {
                current.splice(index, 1);
                // Clear port selections when deselecting asset
                setSelectedPortIds(prev => {
                    const next = new Map(prev);
                    next.delete(assetId);
                    return next;
                });
            } else {
                current.push(assetId);
            }
            return { ...prev, asset_ids: current };
        });
        setIsDirty(true);
    };

    const togglePort = (assetId: string, portId: string) => {
        setSelectedPortIds(prev => {
            const next = new Map(prev);
            const portSet = new Set(next.get(assetId) || []);
            if (portSet.has(portId)) {
                portSet.delete(portId);
            } else {
                portSet.add(portId);
            }
            next.set(assetId, portSet);
            return next;
        });
        setIsDirty(true);
    };

    const toggleTag = (tagId: string) => {
        setFormData(prev => {
            const current = [...prev.tag_ids];
            const index = current.indexOf(tagId);
            if (index > -1) {
                current.splice(index, 1);
            } else {
                current.push(tagId);
            }
            return { ...prev, tag_ids: current };
        });
        setIsDirty(true);
    };

    // Picking a template opens the apply dialog: its text replaces the
    // finding's, its defaults (severity / score / tags) are offered one by
    // one, and the save links the finding to it (template_id).
    const [pendingTemplate, setPendingTemplate] = useState<PickerTemplate | null>(null);
    const [appliedTemplateId, setAppliedTemplateId] = useState<string | undefined>(undefined);
    const pendingChanges = pendingTemplate
        ? templateDefaultChanges(pendingTemplate, formData, scoringModels.map(m => m.id), tags.map(t => t.id))
        : null;
    const applyTemplate = (template: PickerTemplate) => setPendingTemplate(template);

    const confirmApplyTemplate = async (choice: TemplateApplyChoice) => {
        const template = pendingTemplate;
        const changes = pendingChanges;
        setPendingTemplate(null);
        if (template && changes) {
            // Template variables ({{ client.name }} …) are filled in by the
            // backend, as on the new finding page; the raw tokens must never
            // be saved into the finding (they'd reach the report).
            let text: TemplateTextFields = {
                title: template.title, description: template.description, impact: template.impact,
                mitigations: template.mitigations, fix_verification: template.fix_verification,
                references: template.references,
            };
            const engagementId = formData.engagement_id || finding?.engagement_id;
            if (Object.values(text).some(hasTemplateTokens)) {
                if (!engagementId) { toast.error("Couldn't fill in the template variables"); return; }
                try {
                    const r = await resolveTemplateVariables(engagementId, text, formData.asset_ids);
                    text = { ...text, ...r.fields };
                    const msg = unresolvedSummary(r);
                    if (msg) toast.warning(msg);
                } catch (error) {
                    toast.error(apiErrorMessage(error, "Couldn't fill in the template variables; the template wasn't applied"));
                    return;
                }
            }
            setAppliedTemplateId(template.id);
            const score = choice.score ? changes.score : null;
            setFormData(prev => ({
                ...prev,
                title: text.title ?? template.title,
                category: template.category || '',
                description: text.description ?? template.description,
                impact: text.impact || '',
                mitigations: text.mitigations || '',
                fix_verification: text.fix_verification || prev.fix_verification,
                references: text.references || prev.references,
                attack_technique_ids: (template.attack_technique_ids?.length ?? 0) > 0
                    ? template.attack_technique_ids
                    : prev.attack_technique_ids,
                // The defaults the user ticked (the finding's own values otherwise).
                ...(choice.severity && changes.severity ? { severity: changes.severity.to } : {}),
                ...(score ? score.patch : {}),
                ...(choice.tags && changes.addTagIds.length
                    ? { tag_ids: [...new Set([...prev.tag_ids, ...changes.addTagIds])] } : {}),
            }));
            // A scored default: show its model in the picker.
            if (score?.modelId) setScoreModelId(score.modelId);
            setIsDirty(true);
        }
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        // Save sits outside the <form> and Title is on a tab that may not be
        // mounted, so the input's `required` never fires: check here.
        if (!formData.title?.trim()) {
            toast.error('Title is required');
            return;
        }

        // Warn before verifying a finding that still has unresolved discussion threads.
        // Only fires when this save moves it into a peer-reviewed status.
        const previousStatus = finding?.status?.toUpperCase().trim();
        if (
            statuses.has(formData.status, 'needs_peer_review') &&
            !statuses.has(previousStatus, 'needs_peer_review') &&
            (finding?.unresolved_thread_count || 0) > 0
        ) {
            const count = finding!.unresolved_thread_count!;
            const ok = await confirm({
                title: `Set to ${statuses.label(formData.status)} with unresolved comments?`,
                description: `This finding has ${count} unresolved discussion ${count === 1 ? 'thread' : 'threads'}. Setting it to ${statuses.label(formData.status)} now will leave ${count === 1 ? 'that thread' : 'those threads'} open. Continue anyway?`,
                confirmLabel: 'Continue anyway',
                variant: 'warning',
            });
            if (!ok) return;
        }

        const score = parseFloat(formData.cvss_score.toString());

        // Port selection for every linked asset, empty included: an asset
        // whose ports were all deselected must be sent as [] or the old
        // selection stays (the backend only touches assets in the map).
        const assetPortIds: Record<string, string[]> = {};
        for (const assetId of formData.asset_ids || []) {
            assetPortIds[assetId] = [...(selectedPortIds.get(assetId) ?? [])];
        }

        // Strictly pick fields that exist in the Backend FindingUpdate schema
        const payload = {
            title: formData.title,
            // Cleared optional fields go as null (undefined = leave unchanged).
            category: formData.category || null,
            severity: formData.severity,
            status: formData.status,
            description: formData.description,
            impact: formData.impact || null,
            technical_details: formData.technical_details || null,
            steps_to_reproduce: formData.steps_to_reproduce || null,
            mitigations: formData.mitigations || null,
            fix_verification: formData.fix_verification || null,
            references: formData.references || null,
            cvss_score: isNaN(score) ? 0 : score,
            cvss_vector: formData.cvss_vector || null,
            score_model: formData.score_model || undefined,
            score_inputs: formData.score_inputs || undefined,
            classification_level: formData.classification_level || null,
            classification_suffix: formData.classification_suffix || null,
            asset_ids: formData.asset_ids || [],
            asset_port_ids: assetPortIds,
            tag_ids: formData.tag_ids || [],
            attack_technique_ids: formData.attack_technique_ids || [],
            custom_fields: formData.custom_fields,
            // A template applied in this edit: links the finding to it.
            template_id: appliedTemplateId,
        };

        try {
            await updateFinding.mutateAsync({
                id: id,
                ...payload,
            });
            setIsDirty(false);
            // Persist any anchors the saved text moved (awaited so the writes land
            // before we navigate away).
            await Promise.all(Object.values(surfaceRefs.current).map((h) => h?.refreshAnchors()));
            const query = returnEngagementId ? `?engagementId=${returnEngagementId}&tab=${returnTab}` : '';
            router.push(`/findings/${id}${query}`);
        } catch (error) {
            console.error('Failed to update finding:', error);
            const message = apiErrorMessage(error, 'Verification failed. Ensure all fields are valid.');
            toast.error(`Couldn't save the finding: ${message}`);
        }
    };

    if (isLoadingFinding) {
        return (
            <DashboardLayout>
                <div className="flex items-center justify-center min-h-[400px]">
                    <Spinner size="xl" className="text-red-500" />
                </div>
            </DashboardLayout>
        );
    }

    if (!finding) {
        return <RecordUnavailable error={findingError} noun="Finding" backPath="/findings" />;
    }

    return (
        <EngagementWriteGate
            engagementId={finding?.engagement_id}
            permission={ownedPermission('finding_edit', finding?.created_by, currentUserId)}
            action="edit this finding"
            backPath={`/findings/${id}`}
        >
        <DashboardLayout>
          <div className="flex flex-col min-h-full">
            {/* ── Sticky page header ── */}
            <div className="sticky top-0 z-20 bg-slate-950/90 backdrop-blur-md border-b border-slate-800/50">
                <div className="flex items-center justify-between px-6 pt-5 pb-4">
                    <div className="flex items-center gap-4">
                        <Button aria-label="Back"
                            variant="ghost"
                            size="icon"
                            onClick={() => navigateWithGuard(getBackPath())}
                            className="text-slate-400 hover:text-white hover:bg-slate-800"
                        >
                            <ArrowLeft className="h-5 w-5" />
                        </Button>
                        <div>
                            <h1 className="text-2xl font-bold text-white tracking-tight flex items-center gap-2">
                                <Pencil className="h-6 w-6 text-blue-500" /> Edit Finding
                            </h1>
                            <p className="text-slate-400 text-sm mt-0.5 truncate">{finding?.title}</p>
                        </div>
                    </div>
                    <div className="flex items-center gap-3 relative z-30">
                        {activeUsers.length > 0 && <PresenceIndicator users={activeUsers} />}
                        {finding && <VersionHistoryPanel entityType="finding" entityId={id} currentData={finding} liveEdit />}
                        <div className="h-8 w-px bg-slate-800" />
                        <Button
                            variant="outline"
                            onClick={() => setTemplateOpen(true)}
                            className="bg-slate-900/50 border-slate-800 text-slate-300 hover:bg-slate-800 hover:text-white"
                        >
                            <BookOpen className="h-4 w-4 mr-2" />
                            Overwrite with…
                        </Button>
                    </div>
                </div>
            </div>
            <TemplatePickerDialog
                open={templateOpen}
                onOpenChange={setTemplateOpen}
                resource="finding"
                onSelect={applyTemplate}
                title="Select Finding Template"
                description="This will overwrite current fields with the selected template."
            />
            <FindingTemplateApplyDialog
                key={pendingTemplate?.id ?? 'none'}
                template={pendingTemplate}
                changes={pendingChanges}
                tagName={(tagId) => tags.find(t => t.id === tagId)?.name ?? tagId}
                modelLabel={(modelId) => scoringModels.find(m => m.id === modelId)?.label ?? modelId}
                onApply={confirmApplyTemplate}
                onCancel={() => setPendingTemplate(null)}
            />

            <EditLockBanner otherEditors={otherEditors} liveText />

            {/* Main content */}
            <div className="p-6 pb-28 flex-1">
                <form onSubmit={handleSubmit} className="grid gap-6 lg:grid-cols-4">
                    <div className="lg:col-span-3 space-y-6">
                        <Tabs defaultValue="technical" className="w-full">
                            <div className="sticky top-[92px] z-10 -mx-1 px-1 py-1 bg-slate-950/95 backdrop-blur-md rounded-xl">
                            <TabsList className="bg-slate-950/40 border border-slate-800/60 p-1 w-full flex justify-start gap-1 rounded-xl h-12">
                                <TabsTrigger value="overview" className="flex items-center gap-2 px-6 py-2 rounded-lg data-[state=active]:bg-red-500/10 data-[state=active]:text-red-400 font-semibold">
                                    <FileText className="h-4 w-4" /> Overview
                                </TabsTrigger>
                                <TabsTrigger value="technical" className="flex items-center gap-2 px-6 py-2 rounded-lg data-[state=active]:bg-blue-500/10 data-[state=active]:text-blue-400 font-semibold">
                                    <Terminal className="h-4 w-4" /> Technical
                                </TabsTrigger>
                                <TabsTrigger value="remediation" className="flex items-center gap-2 px-6 py-2 rounded-lg data-[state=active]:bg-green-500/10 data-[state=active]:text-green-400 font-semibold">
                                    <Shield className="h-4 w-4" /> Remediation
                                </TabsTrigger>
                                <TabsTrigger value="assets" className="flex items-center gap-2 px-6 py-2 rounded-lg data-[state=active]:bg-primary/10 data-[state=active]:text-primary font-semibold">
                                    <Target className="h-4 w-4" /> Assets
                                </TabsTrigger>
                                {hasCustomFields && (
                                    <TabsTrigger value="custom" className="flex items-center gap-2 px-6 py-2 rounded-lg data-[state=active]:bg-amber-500/10 data-[state=active]:text-amber-400 font-semibold">
                                        <ListPlus className="h-4 w-4" /> Custom Fields
                                    </TabsTrigger>
                                )}
                            </TabsList>
                            </div>

                            <div className="mt-6">
                                <TabsContent value="overview">
                                    <Card className="border-slate-800 bg-slate-900/40 backdrop-blur-xs border-t-0 rounded-t-none">
                                        <CardContent className="pt-6 space-y-6">
                                            <div className="grid grid-cols-2 gap-4">
                                                <div className="space-y-2">
                                                    <Label className="text-slate-300 uppercase text-[10px]">Title *</Label>
                                                    <Input value={formData.title} onChange={(e) => handleChange('title', e.target.value)} required className="bg-slate-950/50 border-slate-800 text-white h-11" />
                                                </div>
                                                <div className="space-y-2">
                                                    <Label className="text-slate-300 uppercase text-[10px]">Category</Label>
                                                    <Select key={`${finding?.id}-${formData.category}`} value={categorySelect.value} onValueChange={(value) => handleChange('category', value)}>
                                                        <SelectTrigger className="bg-slate-950/50 border-slate-800 text-white h-11">
                                                            <SelectValue placeholder="Select category…" />
                                                        </SelectTrigger>
                                                        <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                                            {categorySelect.options.map((name) => (
                                                                <SelectItem key={name} value={name}>
                                                                    {name}
                                                                </SelectItem>
                                                            ))}
                                                        </SelectContent>
                                                    </Select>
                                                </div>
                                            </div>
                                            <EntityClassificationField
                                                engagementId={formData.engagement_id}
                                                level={formData.classification_level || null}
                                                suffix={formData.classification_suffix || null}
                                                inheritLabel="Inherit (engagement default)"
                                                label="Classification Marking"
                                                onChange={(lvl, suf) => {
                                                    handleChange('classification_level', lvl || '');
                                                    handleChange('classification_suffix', suf || '');
                                                }}
                                            />
                                            <div className="space-y-4">
                                                <Label className="text-slate-300 uppercase text-[10px]">Description *</Label>
                                                <AnnotationSurface collaborative value={formData.description} onChange={(val, m) => handleChange('description', val, m)} canEdit ref={(h) => { surfaceRefs.current['description'] = h; }} resourceType="finding" resourceId={id} field="description" minHeight="400px" fieldContext={{ resourceType: 'finding', fieldName: 'Description', entityContext: buildFindingContext(formData), draft: { resourceType: 'finding', field: 'description', resourceId: id } }} engagementId={formData.engagement_id} />
                                            </div>
                                            <div className="space-y-4">
                                                <Label className="text-slate-300 uppercase text-[10px]">Impact</Label>
                                                <AnnotationSurface collaborative value={formData.impact} onChange={(val, m) => handleChange('impact', val, m)} canEdit ref={(h) => { surfaceRefs.current['impact'] = h; }} resourceType="finding" resourceId={id} field="impact" minHeight="300px" fieldContext={{ resourceType: 'finding', fieldName: 'Impact', entityContext: buildFindingContext(formData), draft: { resourceType: 'finding', field: 'impact', resourceId: id } }} engagementId={formData.engagement_id} />
                                            </div>
                                        </CardContent>
                                    </Card>
                                </TabsContent>

                                <TabsContent value="technical">
                                    <Card className="border-slate-800 bg-slate-900/40 backdrop-blur-xs border-t-0 rounded-t-none">
                                        <CardContent className="pt-6 space-y-6">
                                            <div className="space-y-4">
                                                <Label className="text-slate-300 uppercase text-[10px]">Steps to Reproduce</Label>
                                                <AnnotationSurface collaborative value={formData.steps_to_reproduce} onChange={(val, m) => handleChange('steps_to_reproduce', val, m)} canEdit ref={(h) => { surfaceRefs.current['steps_to_reproduce'] = h; }} resourceType="finding" resourceId={id} field="steps_to_reproduce" minHeight="300px" fieldContext={{ resourceType: 'finding', fieldName: 'Steps to Reproduce', entityContext: buildFindingContext(formData), draft: { resourceType: 'finding', field: 'steps_to_reproduce', resourceId: id } }} engagementId={formData.engagement_id} />
                                            </div>
                                            <div className="space-y-4">
                                                <Label className="text-slate-300 uppercase text-[10px]">Technical Details</Label>
                                                <AnnotationSurface collaborative value={formData.technical_details} onChange={(val, m) => handleChange('technical_details', val, m)} canEdit ref={(h) => { surfaceRefs.current['technical_details'] = h; }} resourceType="finding" resourceId={id} field="technical_details" minHeight="300px" fieldContext={{ resourceType: 'finding', fieldName: 'Technical Details', entityContext: buildFindingContext(formData), draft: { resourceType: 'finding', field: 'technical_details', resourceId: id } }} engagementId={formData.engagement_id} />
                                            </div>
                                        </CardContent>
                                    </Card>
                                </TabsContent>

                                <TabsContent value="remediation">
                                    <Card className="border-slate-800 bg-slate-900/40 backdrop-blur-xs border-t-0 rounded-t-none">
                                        <CardContent className="pt-6 space-y-6">
                                            <div className="space-y-4">
                                                <Label className="text-slate-300 uppercase text-[10px]">Mitigations</Label>
                                                <AnnotationSurface collaborative value={formData.mitigations} onChange={(val, m) => handleChange('mitigations', val, m)} canEdit ref={(h) => { surfaceRefs.current['mitigations'] = h; }} resourceType="finding" resourceId={id} field="mitigations" minHeight="250px" fieldContext={{ resourceType: 'finding', fieldName: 'Mitigations', entityContext: buildFindingContext(formData), draft: { resourceType: 'finding', field: 'mitigations', resourceId: id } }} engagementId={formData.engagement_id} />
                                            </div>
                                            <div className="space-y-4">
                                                <Label className="text-slate-300 uppercase text-[10px]">How to confirm the fix</Label>
                                                <AnnotationSurface collaborative value={formData.fix_verification} onChange={(val, m) => handleChange('fix_verification', val, m)} canEdit ref={(h) => { surfaceRefs.current['fix_verification'] = h; }} resourceType="finding" resourceId={id} field="fix_verification" minHeight="150px" placeholder="The check that shows the issue is gone, e.g. rerun the request and expect a 403…" fieldContext={{ resourceType: 'finding', fieldName: 'How to confirm the fix', entityContext: buildFindingContext(formData), draft: { resourceType: 'finding', field: 'fix_verification', resourceId: id } }} engagementId={formData.engagement_id} />
                                            </div>
                                            <div className="space-y-4">
                                                <Label className="text-slate-300 uppercase text-[10px]">References</Label>
                                                <AnnotationSurface collaborative value={formData.references} onChange={(val, m) => handleChange('references', val, m)} canEdit ref={(h) => { surfaceRefs.current['references'] = h; }} resourceType="finding" resourceId={id} field="references" minHeight="200px" fieldContext={{ resourceType: 'finding', fieldName: 'References', entityContext: buildFindingContext(formData), draft: { resourceType: 'finding', field: 'references', resourceId: id } }} engagementId={formData.engagement_id} />
                                            </div>
                                        </CardContent>
                                    </Card>
                                </TabsContent>

                                <TabsContent value="assets">
                                    <Card className="border-slate-800 bg-slate-900/40 backdrop-blur-xs border-t-0 rounded-t-none">
                                        <CardContent className="pt-6">
                                            {assets.length === 0 ? (
                                                <div className="text-center py-12 border border-dashed border-slate-800 rounded-xl">
                                                    <Target className="h-12 w-12 mx-auto mb-4 text-slate-700" />
                                                    <p className="text-slate-400 font-medium">No assets found for this engagement</p>
                                                    <p className="text-slate-500 text-xs mt-1">Visit the Assets tab to add some first.</p>
                                                </div>
                                            ) : (
                                                <>
                                                    <div className="mb-4 relative">
                                                        <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                                                        <Input
                                                            value={assetSearch}
                                                            onChange={(e) => setAssetSearch(e.target.value)}
                                                            placeholder="Search assets by name, IP, hostname, type…"
                                                            className="pl-10 bg-slate-950/50 border-slate-800 text-white h-10 focus:ring-primary/30"
                                                        />
                                                        {assetSearch && (
                                                            <span className="absolute right-3 top-1/2 -translate-y-1/2 text-[10px] text-slate-500">
                                                                {filteredAssets.length} of {assets.length}
                                                            </span>
                                                        )}
                                                    </div>
                                                    <ScrollArea className="h-[400px] pr-4">
                                                        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                                                            {filteredAssets.map((asset) => (
                                                                <div key={asset.id} className="space-y-1">
                                                                    <div
                                                                        className={cn(
                                                                            "flex items-center space-x-3 p-3 rounded-lg border cursor-pointer",
                                                                            formData.asset_ids.includes(asset.id) ? "bg-primary/10 border-primary/40" : "bg-slate-950/30 border-slate-800"
                                                                        )}
                                                                    >
                                                                        <Checkbox
                                                                            id={`edit-asset-${asset.id}`}
                                                                            checked={formData.asset_ids.includes(asset.id)}
                                                                            onCheckedChange={() => toggleAsset(asset.id)}
                                                                        />
                                                                        <Label
                                                                            htmlFor={`edit-asset-${asset.id}`}
                                                                            className="flex-1 flex flex-col min-w-0 cursor-pointer"
                                                                        >
                                                                            <div className="flex items-center gap-2">
                                                                                <span className="text-sm font-bold text-white truncate">{asset.name}</span>
                                                                                {(() => {
                                                                                    const normalized = asset.asset_type?.replace(/_/g, ' ').toLowerCase();
                                                                                    const typeConfig = assetTypes.find(t => t.name.toLowerCase() === normalized);
                                                                                    const color = typeConfig?.color || '#64748b';
                                                                                    const r = parseInt(color.slice(1, 3), 16);
                                                                                    const g = parseInt(color.slice(3, 5), 16);
                                                                                    const b = parseInt(color.slice(5, 7), 16);
                                                                                    return (
                                                                                        <Badge className="text-[8px] px-1.5 py-0 h-4 border-none uppercase font-bold shrink-0"
                                                                                            style={{ backgroundColor: `rgba(${r},${g},${b},0.15)`, color: color }}
                                                                                        >
                                                                                            {asset.asset_type?.replace(/_/g, ' ')}
                                                                                        </Badge>
                                                                                    );
                                                                                })()}
                                                                            </div>
                                                                            <span className="text-[10px] text-slate-500 font-mono truncate uppercase mt-0.5">{asset.identifier}</span>
                                                                        </Label>
                                                                    </div>
                                                                    {/* Port selection for selected assets */}
                                                                    {formData.asset_ids.includes(asset.id) && asset.ports && asset.ports.length > 0 && (
                                                                        <div className="ml-8 p-2 bg-slate-950/30 rounded-lg border border-slate-800/40 space-y-1">
                                                                            <span className="text-[9px] font-bold text-slate-500 uppercase tracking-wider">Select Ports</span>
                                                                            <div className="flex flex-wrap gap-1.5">
                                                                                {asset.ports.map((port) => {
                                                                                    const isSelected = selectedPortIds.get(asset.id)?.has(port.id) || false;
                                                                                    return (
                                                                                        <button
                                                                                            key={port.id}
                                                                                            type="button"
                                                                                            onClick={() => togglePort(asset.id, port.id)}
                                                                                            className={cn(
                                                                                                "text-[9px] px-2 py-0.5 rounded font-mono font-bold border transition-all",
                                                                                                isSelected
                                                                                                    ? port.state === 'OPEN' ? 'bg-green-500/20 border-green-500/40 text-green-400'
                                                                                                        : port.state === 'FILTERED' ? 'bg-yellow-500/20 border-yellow-500/40 text-yellow-400'
                                                                                                            : 'bg-cyan-500/20 border-cyan-500/40 text-cyan-400'
                                                                                                    : 'bg-slate-900/40 border-slate-700/40 text-slate-500 hover:border-slate-600'
                                                                                            )}
                                                                                        >
                                                                                            {port.port_number}/{port.protocol}
                                                                                            {port.service_name && ` (${port.service_name})`}
                                                                                        </button>
                                                                                    );
                                                                                })}
                                                                            </div>
                                                                        </div>
                                                                    )}
                                                                </div>
                                                            ))}

                                                        </div>
                                                    </ScrollArea>
                                                </>
                                            )}
                                        </CardContent>
                                    </Card>
                                </TabsContent>

                                {hasCustomFields && (
                                    <TabsContent value="custom">
                                        <Card className="border-slate-800 bg-slate-900/50">
                                            <CardContent className="pt-6">
                                                <CustomFieldsForm
                                                    entity="finding"
                                                    value={formData.custom_fields}
                                                    onChange={(cf) => handleChange('custom_fields', cf)}
                                                    engagementId={formData.engagement_id}
                                                    hideHeading
                                                />
                                            </CardContent>
                                        </Card>
                                    </TabsContent>
                                )}
                            </div>
                        </Tabs>
                    </div>

                    {/* Sidebar */}
                    <div className="space-y-6 lg:sticky lg:top-[92px] self-start lg:max-h-[calc(100vh-108px)] lg:overflow-y-auto custom-scrollbar">
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-md overflow-hidden">
                            <div className="h-1.5 bg-linear-to-r from-blue-500 to-indigo-500" />
                            <CardHeader className="pb-4">
                                <CardTitle className="text-sm font-bold text-slate-200 tracking-wider uppercase">Classification</CardTitle>
                            </CardHeader>
                            <CardContent className="space-y-6">
                                <div className="space-y-3">
                                    <Label className="text-slate-400 text-xs font-semibold uppercase tracking-widest">Severity</Label>
                                    <Select
                                        key={`${finding?.id}-${formData.severity}`}
                                        value={formData.severity}
                                        onValueChange={(val) => handleChange('severity', val)}
                                    >
                                        <SelectTrigger className={cn("bg-slate-950/50 border-slate-800 text-white font-bold h-11", severities.find(s => s.value === formData.severity)?.color)}>
                                            <SelectValue />
                                        </SelectTrigger>
                                        <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                            {severities.map((s) => (
                                                <SelectItem key={s.value} value={s.value} className={cn("font-bold my-1 mx-1 rounded-md", s.color)}>{s.label}</SelectItem>
                                            ))}
                                        </SelectContent>
                                    </Select>
                                </div>
                                <div className="space-y-3">
                                    <Label className="text-slate-400 text-xs font-semibold uppercase tracking-widest">Status</Label>
                                    <Select key={`${finding?.id}-${formData.status}`} value={formData.status} onValueChange={(val) => handleChange('status', val)}>
                                        <SelectTrigger className="bg-slate-950/50 border-slate-800 text-white h-11"><SelectValue /></SelectTrigger>
                                        <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                            {statuses.list.map((s) => <SelectItem key={s.key} value={s.key}>{s.label}</SelectItem>)}
                                        </SelectContent>
                                    </Select>
                                </div>
                                <div className="space-y-3 pt-2">
                                    <Label className="text-slate-400 text-xs font-semibold uppercase tracking-widest">Scoring Model</Label>
                                    <Select value={scoreModelId} onValueChange={setScoreModelId} disabled={scoringLocked}>
                                        <SelectTrigger className="bg-slate-950/50 border-slate-800 text-white h-10 text-xs">
                                            <SelectValue />
                                        </SelectTrigger>
                                        <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                            {scoringModels.map((m) => (
                                                <SelectItem key={m.id} value={m.id}>{m.label}</SelectItem>
                                            ))}
                                        </SelectContent>
                                    </Select>
                                    {scorePolicyIssue ? (
                                        <p className="flex items-start gap-1.5 rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1.5 text-[11px] text-amber-300">
                                            <AlertTriangle className="h-3.5 w-3.5 mt-px shrink-0" />
                                            {scoreModelPolicyMessage(scorePolicyIssue)}
                                        </p>
                                    ) : storedModelId !== scoreModelId && (formData.score_model || formData.cvss_vector || Number(formData.cvss_score) > 0) ? (
                                        <p className="text-[11px] text-slate-500">
                                            Use Calc to rescore with {scoreModelLabel}; the current score stays until you apply.
                                        </p>
                                    ) : null}
                                    <div className="flex items-center justify-between mb-2 pt-1">
                                        <Label className="text-slate-400 text-xs font-semibold uppercase tracking-widest">{scoreModelLabel}</Label>
                                        <div className="flex items-center gap-2">
                                            <Button
                                                type="button"
                                                variant="outline"
                                                size="sm"
                                                onClick={() => setCvssCalcOpen(true)}
                                                {...track('finding.cvss.calculator')}
                                                className="h-5 px-2 text-[10px] border-slate-700 text-amber-500 hover:text-amber-400 hover:bg-amber-500/10 gap-1"
                                            >
                                                <Calculator className="h-3 w-3" />
                                                Calc
                                            </Button>
                                            <Badge variant="secondary" className="bg-slate-800 text-white border-none font-mono px-1.5 py-0 h-5">
                                                {formData.cvss_score}
                                            </Badge>
                                        </div>
                                    </div>
                                    <Input
                                        type="number"
                                        step="0.1"
                                        min="0"
                                        max="10"
                                        value={formData.cvss_score}
                                        onChange={(e) => handleChange('cvss_score', e.target.value)}
                                        className="bg-slate-950/50 border-slate-800 text-white h-11 text-center font-bold font-mono text-lg"
                                    />
                                    <Input value={formData.cvss_vector} onChange={(e) => handleChange('cvss_vector', e.target.value)} placeholder="CVSS:3.1/AV:N/AC:L…" className="bg-slate-950/50 border-slate-800 text-[10px] font-mono h-9" />
                                </div>

                                <ScoringCalculatorModal
                                    open={cvssCalcOpen}
                                    onOpenChange={setCvssCalcOpen}
                                    modelId={scoreModelId}
                                    initialInputs={storedModelId === scoreModelId ? formData.score_inputs : null}
                                    onApply={(r) => {
                                        handleChange('cvss_score', r.score ?? '');
                                        handleChange('cvss_vector', r.vector ?? '');
                                        handleChange('severity', r.severity);
                                        handleChange('score_model', r.model_id);
                                        handleChange('score_inputs', r.inputs);
                                    }}
                                />

                                <Separator className="bg-slate-800/40" />

                                <div className="space-y-3">
                                    <Label className="text-slate-400 text-xs font-semibold uppercase tracking-widest flex items-center justify-between">
                                        Tags
                                        <Badge variant="outline" className="text-[10px] px-1.5 h-4 border-slate-800 text-slate-500">{formData.tag_ids.length} selected</Badge>
                                    </Label>
                                    <div className="grid grid-cols-1 gap-1.5 max-h-[200px] overflow-y-auto pr-2 custom-scrollbar">
                                        {isLoadingTags ? (
                                            <PageLoader size="md" className="py-4" />
                                        ) : (
                                            tags.map(tag => (
                                                <div
                                                    key={tag.id}
                                                    {...checkable(formData.tag_ids.includes(tag.id), () => toggleTag(tag.id))}
                                                    className={cn(
                                                        "flex items-center gap-2 p-2 rounded-lg border cursor-pointer transition-all",
                                                        formData.tag_ids.includes(tag.id)
                                                            ? "bg-slate-800/40 border-slate-700 shadow-xs"
                                                            : "bg-slate-950/20 border-transparent hover:bg-slate-900/40"
                                                    )}
                                                >
                                                    <div
                                                        className="w-2 h-2 rounded-full shrink-0"
                                                        style={{ backgroundColor: tag.color ?? undefined }}
                                                    />
                                                    <span className={cn(
                                                        "text-xs font-medium truncate flex-1",
                                                        formData.tag_ids.includes(tag.id) ? "text-white" : "text-slate-400"
                                                    )}>
                                                        {tag.name}
                                                    </span>
                                                    {formData.tag_ids.includes(tag.id) && (
                                                        <CheckCircle2 className="h-3 w-3 text-green-500" />
                                                    )}
                                                </div>
                                            ))
                                        )}
                                    </div>
                                </div>

                                <Separator className="bg-slate-800/40" />

                                <div className="space-y-3">
                                    <Label className="text-slate-400 text-xs font-semibold uppercase tracking-widest">ATT&CK Techniques</Label>
                                    <TechniquePicker
                                        value={formData.attack_technique_ids}
                                        onChange={(ids) => handleChange('attack_technique_ids', ids)}
                                    />
                                </div>
                            </CardContent>
                        </Card>
                    </div>
                </form>
            </div>

            {/* ── Save bar — only when dirty, pinned to the bottom ── */}
            <div className={cn(
                'sticky bottom-0 z-30 border-t transition-all duration-200',
                isDirty
                    ? 'border-blue-500/30 bg-slate-950/95 backdrop-blur-md'
                    : 'h-0 overflow-hidden border-transparent opacity-0 pointer-events-none'
            )}>
                <div className="px-6 pr-20 py-3 flex items-center justify-between gap-4">
                    <UnsavedBadge />
                    <div className="flex items-center gap-2">
                        <Button
                            variant="ghost" size="sm"
                            onClick={() => navigateWithGuard(getBackPath())}
                            className="text-slate-400 hover:text-white"
                        >
                            Discard
                        </Button>
                        <Button
                            onClick={handleSubmit}
                            disabled={updateFinding.isPending}
                            className={cn(
                                'gap-2',
                                hasConcurrentEditor && 'bg-amber-600 hover:bg-amber-500 text-white'
                            )}
                            size="sm"
                            title={hasConcurrentEditor ? 'Another user is editing — saving will overwrite their work' : undefined}
                        >
                            {updateFinding.isPending ? <Spinner /> : <Save className="h-4 w-4" />}
                            {hasConcurrentEditor ? 'Save anyway' : 'Save Changes'}
                        </Button>
                    </div>
                </div>
            </div>
          </div>

            <ConfirmDialog />
        </DashboardLayout>
        </EngagementWriteGate>
    );
}

