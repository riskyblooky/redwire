/**
 * admin/page.tsx — Admin Console
 *
 * Centralised administration hub presented as a tabbed interface.
 * Tabs (selected via ?tab=, kept in sync with the URL; Taxonomy, Permissions
 * and Security keep their sub-tab in ?sub=):
 *  - Operators: delegated to `<OperatorsManagement>` (server-paged user
 *    table, filters in ?op_*, CSV export, bulk actions).
 *  - Permissions: delegated to `<PermissionsManagement>`.
 *  - Invite Codes: delegated to `<RegistrationCodeManagement>`.
 *  - Taxonomy: configurable types for engagements, findings, assets, etc.
 *  - Auth & Sessions: SSO, session timeout, MFA settings.
 *  - API Tokens: personal + service account token management.
 *  - Wordlists: uploaded wordlists for brute-force/dictionary ops.
 *  - AI Assistant: LLM provider & prompt configuration.
 *  - Skills: category/skill CRUD with colour-coded categories and a
 *    "Seed Default Skills" bootstrap action.
 *  - Widgets: dashboard widget management.
 *
 * The inline `SkillsAdminPanel` component handles category CRUD, skill
 * CRUD, colour pickers, inline editing, and the seed-defaults flow.
 */
'use client';

import { useState } from 'react';
import { ReadOnlyNotice } from '@/components/admin/read-only-notice';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import {
    Shield, Users, XCircle, Trash2, Pencil, Check, Ticket, Layers, Lock, KeyRound, BookOpen, Brain, Radar, Plus,
    LayoutGrid, Plug, Mail, History, ListPlus, SlidersHorizontal, ShieldAlert, BarChart3, Info,
} from 'lucide-react';
import { useAuthStore } from '@/stores/auth-store';
import { useGlobalPermission, useGlobalPermissions } from '@/lib/hooks/use-permissions';
import { canSeeAdminTab, ADMIN_TAB_ORDER } from '@/lib/admin-tabs';
import { useUrlTab } from '@/lib/hooks/use-url-tab';
import { apiErrorMessage } from '@/lib/api';
import { pluralize } from '@/lib/utils';
import { toast } from 'sonner';
import { Input } from '@/components/ui/input';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';

import { RegistrationCodeManagement } from '@/components/admin/registration-codes';
import { PermissionsManagement } from '@/components/admin/permissions-management';
import { StatsScopeSettings } from '@/components/admin/stats-scope-settings';
import { PeerReviewSettings } from '@/components/admin/peer-review-settings';
import { ReportReviewSettings } from '@/components/admin/report-review-settings';
import { FindingHistorySettings } from '@/components/admin/finding-history-settings';
import { InfraSettings } from '@/components/admin/infra-settings';
import { FindingStatusSettings } from '@/components/admin/finding-status-settings';
import { DetectionResultSettings } from '@/components/admin/detection-result-settings';
import { TemplateWorkflowSettings } from '@/components/admin/template-workflow-settings';
import { PageReminderSettings } from '@/components/admin/page-reminder-settings';
import { ScoringPolicySettings } from '@/components/admin/scoring-policy-settings';
import { TypeManagement } from '@/components/admin/type-management';
import { AuthSettingsManagement } from '@/components/admin/auth-settings';
import { ApiTokenManagement } from '@/components/admin/api-token-management';
import { WordlistManagement } from '@/components/admin/wordlist-management';
import { AiSettingsManagement } from '@/components/admin/ai-settings';
import {
    useSkillCategories,
    useCreateSkillCategory,
    useUpdateSkillCategory,
    useDeleteSkillCategory,
    useCreateSkill,
    useDeleteSkill,
    useSeedSkills,
} from '@/lib/hooks/use-skills';
import type { SkillCategory, Skill } from '@/lib/hooks/use-skills';
import { WidgetManagement } from '@/components/admin/widget-management';
import CustomFieldsManagement from '@/components/admin/custom-fields-management';
import { PluginManagement } from '@/components/admin/plugin-management';
import EmailSettings from '@/components/admin/email-settings';
import { DeletedEngagementLogs } from '@/components/admin/deleted-engagement-logs';
import { SecurityCenter } from '@/components/admin/security-center';
import { UsageAnalytics } from '@/components/admin/usage-analytics';
import { AboutPanel } from '@/components/admin/about-panel';
import { OperatorsManagement } from '@/components/admin/operators-management';
import {
    Tabs,
    TabsContent,
    TabsList,
    TabsTrigger,
} from '@/components/ui/tabs';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';

export default function AdminPage() {
    const { user } = useAuthStore();
    const { data: myPerms = [] } = useGlobalPermissions();
    const isAdminView = !!user?.reads_admin_settings;
    const show = (tab: string) => canSeeAdminTab(tab, isAdminView, myPerms);
    const canManageStatsPages = useGlobalPermission('manage_stats_pages');
    const canManageSiteSettings = useGlobalPermission('manage_site_settings');
    // The tab follows ?tab= both ways (links, Back/Forward, the command
    // palette). A tab the user can't see falls back to the first one they
    // can (delegated permission-holders won't have 'users'); switching tabs
    // drops the old tab's ?sub=.
    const visibleTabs = ADMIN_TAB_ORDER.filter(show);
    const [activeTab, setActiveTab] = useUrlTab('tab', visibleTabs, visibleTabs[0] || 'about', ['sub', 'op_*']);

    return (
        <DashboardLayout>
            <PageShell>
                <PageHeader icon={Shield} title="Admin Console" />

                <Tabs value={activeTab} onValueChange={setActiveTab} className="space-y-6">
                    <TabsList className="bg-slate-950/40 border border-slate-800/50 rounded-xl p-1 backdrop-blur-sm h-auto flex-wrap justify-start gap-0.5">
                        {show('users') && (
<TabsTrigger value="users" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-indigo-500/10 data-[state=active]:text-indigo-400 data-[state=active]:shadow-[0_0_12px_rgba(99,102,241,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <Users className="h-3.5 w-3.5" /> Operators
                        </TabsTrigger>
)}
                        {show('security') && (
<TabsTrigger value="security" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-red-500/10 data-[state=active]:text-red-400 data-[state=active]:shadow-[0_0_12px_rgba(239,68,68,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <ShieldAlert className="h-3.5 w-3.5" /> Security
                        </TabsTrigger>
)}
                        {show('usage') && (
<TabsTrigger value="usage" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-primary/10 data-[state=active]:text-primary data-[state=active]:shadow-[0_0_12px_rgba(168,85,247,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <BarChart3 className="h-3.5 w-3.5" /> Usage
                        </TabsTrigger>
)}
                        {show('permissions') && (
<TabsTrigger value="permissions" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-primary/10 data-[state=active]:text-primary data-[state=active]:shadow-[0_0_12px_rgba(168,85,247,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <Shield className="h-3.5 w-3.5" /> Permissions
                        </TabsTrigger>
)}
                        {show('policies') && (
<TabsTrigger value="policies" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-sky-500/10 data-[state=active]:text-sky-400 data-[state=active]:shadow-[0_0_12px_rgba(14,165,233,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <SlidersHorizontal className="h-3.5 w-3.5" /> Policies
                        </TabsTrigger>
)}
                        {show('registration-codes') && (
<TabsTrigger value="registration-codes" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-amber-500/10 data-[state=active]:text-amber-400 data-[state=active]:shadow-[0_0_12px_rgba(245,158,11,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <Ticket className="h-3.5 w-3.5" /> Invite Codes
                        </TabsTrigger>
)}
                        {show('types') && (
<TabsTrigger value="types" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-cyan-500/10 data-[state=active]:text-cyan-400 data-[state=active]:shadow-[0_0_12px_rgba(6,182,212,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <Layers className="h-3.5 w-3.5" /> Taxonomy
                        </TabsTrigger>
)}
                        {show('authentication') && (
<TabsTrigger value="authentication" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-green-500/10 data-[state=active]:text-green-400 data-[state=active]:shadow-[0_0_12px_rgba(34,197,94,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <Lock className="h-3.5 w-3.5" /> Auth & Sessions
                        </TabsTrigger>
)}
                        {show('api-tokens') && (
<TabsTrigger value="api-tokens" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-rose-500/10 data-[state=active]:text-rose-400 data-[state=active]:shadow-[0_0_12px_rgba(244,63,94,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <KeyRound className="h-3.5 w-3.5" /> API Tokens
                        </TabsTrigger>
)}
                        {show('wordlists') && (
<TabsTrigger value="wordlists" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-teal-500/10 data-[state=active]:text-teal-400 data-[state=active]:shadow-[0_0_12px_rgba(20,184,166,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <BookOpen className="h-3.5 w-3.5" /> Wordlists
                        </TabsTrigger>
)}
                        {show('ai') && (
<TabsTrigger value="ai" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-violet-500/10 data-[state=active]:text-violet-400 data-[state=active]:shadow-[0_0_12px_rgba(139,92,246,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <Brain className="h-3.5 w-3.5" /> AI Assistant
                        </TabsTrigger>
)}
                        {show('skills') && (
<TabsTrigger value="skills" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-pink-500/10 data-[state=active]:text-pink-400 data-[state=active]:shadow-[0_0_12px_rgba(236,72,153,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <Radar className="h-3.5 w-3.5" /> Skills
                        </TabsTrigger>
)}
                        {show('widgets') && (
<TabsTrigger value="widgets" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-fuchsia-500/10 data-[state=active]:text-fuchsia-400 data-[state=active]:shadow-[0_0_12px_rgba(217,70,239,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <LayoutGrid className="h-3.5 w-3.5" /> Widgets
                        </TabsTrigger>
)}
                        {show('custom-fields') && (
<TabsTrigger value="custom-fields" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-violet-500/10 data-[state=active]:text-violet-400 data-[state=active]:shadow-[0_0_12px_rgba(139,92,246,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <ListPlus className="h-3.5 w-3.5" /> Custom Fields
                        </TabsTrigger>
)}
                        {show('plugins') && (
<TabsTrigger value="plugins" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-emerald-500/10 data-[state=active]:text-emerald-400 data-[state=active]:shadow-[0_0_12px_rgba(16,185,129,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <Plug className="h-3.5 w-3.5" /> Plugins
                        </TabsTrigger>
)}
                        {show('email') && (
<TabsTrigger value="email" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-blue-500/10 data-[state=active]:text-blue-400 data-[state=active]:shadow-[0_0_12px_rgba(59,130,246,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <Mail className="h-3.5 w-3.5" /> Email
                        </TabsTrigger>
)}
                        {show('audit') && (
<TabsTrigger value="audit" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-slate-500/10 data-[state=active]:text-slate-200 data-[state=active]:shadow-[0_0_12px_rgba(148,163,184,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <History className="h-3.5 w-3.5" /> Audit
                        </TabsTrigger>
)}
<TabsTrigger value="about" className="rounded-lg px-3 py-2 text-xs font-semibold transition-all duration-200 data-[state=active]:bg-slate-500/10 data-[state=active]:text-slate-200 data-[state=active]:shadow-[0_0_12px_rgba(148,163,184,0.15)] hover:bg-slate-800/60 hover:text-slate-200 gap-1.5">
                            <Info className="h-3.5 w-3.5" /> About
                        </TabsTrigger>
                    </TabsList>

                    {show('users') && (
<TabsContent value="users" className="space-y-6">
                        <OperatorsManagement />
                    </TabsContent>
)}

                    {show('security') && (
<TabsContent value="security" className="space-y-6">
                        <SecurityCenter />
                    </TabsContent>
)}

                    {show('usage') && (
<TabsContent value="usage" className="space-y-6">
                        <UsageAnalytics />
                    </TabsContent>
)}

                    {show('permissions') && (
<TabsContent value="permissions" className="space-y-6">
                        <PermissionsManagement />
                    </TabsContent>
)}

                    {show('policies') && (
<TabsContent value="policies" className="space-y-6">
                        {(isAdminView || canManageStatsPages) && <StatsScopeSettings />}
                        {(isAdminView || canManageSiteSettings) && (
                            <>
                                <FindingStatusSettings />
                                <DetectionResultSettings />
                                <TemplateWorkflowSettings />
                                <PeerReviewSettings />
                                <ReportReviewSettings />
                                <FindingHistorySettings />
                                <ScoringPolicySettings />
                                <InfraSettings />
                                <PageReminderSettings />
                            </>
                        )}
                    </TabsContent>
)}

                    {show('registration-codes') && (
<TabsContent value="registration-codes" className="space-y-6">
                        <RegistrationCodeManagement />
                    </TabsContent>
)}

                    {show('types') && (
<TabsContent value="types" className="space-y-6">
                        <TypeManagement />
                    </TabsContent>
)}

                    {show('authentication') && (
<TabsContent value="authentication" className="space-y-6">
                        <AuthSettingsManagement />
                    </TabsContent>
)}

                    {show('api-tokens') && (
<TabsContent value="api-tokens" className="space-y-6">
                        <ApiTokenManagement />
                    </TabsContent>
)}

                    {show('wordlists') && (
<TabsContent value="wordlists" className="space-y-6">
                        <WordlistManagement />
                    </TabsContent>
)}

                    {show('ai') && (
<TabsContent value="ai" className="space-y-6">
                        <AiSettingsManagement />
                    </TabsContent>
)}

                    {show('skills') && (
<TabsContent value="skills" className="space-y-6">
                        <SkillsAdminPanel />
                    </TabsContent>
)}

                    {show('widgets') && (
<TabsContent value="widgets" className="space-y-6">
                        <WidgetManagement />
                    </TabsContent>
)}

                    {show('custom-fields') && (
<TabsContent value="custom-fields" className="space-y-6">
                        <CustomFieldsManagement />
                    </TabsContent>
)}

                    {show('plugins') && (
<TabsContent value="plugins" className="space-y-6">
                        <PluginManagement />
                    </TabsContent>
)}

                    {show('email') && (
<TabsContent value="email" className="space-y-6">
                        <EmailSettings />
                    </TabsContent>
)}
                    {show('audit') && (
<TabsContent value="audit" className="space-y-6">
                        <DeletedEngagementLogs />
                    </TabsContent>
)}

                    <TabsContent value="about" className="space-y-6">
                        <AboutPanel />
                    </TabsContent>
                </Tabs>

            </PageShell>
        </DashboardLayout>
    );
}


// ═══════════════════════════════════════════════════════════════════
//  SKILLS ADMIN PANEL
// ═══════════════════════════════════════════════════════════════════

function SkillsAdminPanel() {
    const { data: categories = [], isLoading, isError, error, refetch } = useSkillCategories();
    const createCategory = useCreateSkillCategory();
    const updateCategory = useUpdateSkillCategory();
    const deleteCategory = useDeleteSkillCategory();
    const createSkill = useCreateSkill();
    const deleteSkill = useDeleteSkill();
    const seedSkills = useSeedSkills();
    // Each action needs its own permission (backend routers/skills.py).
    const canManageCategories = useGlobalPermission('skill_manage_categories');
    const canCreateSkill = useGlobalPermission('skill_create');
    const canDeleteSkill = useGlobalPermission('skill_delete');

    const [newCatName, setNewCatName] = useState('');
    const [newCatColor, setNewCatColor] = useState('#6366f1');
    const [newSkillName, setNewSkillName] = useState('');
    const [newSkillCatId, setNewSkillCatId] = useState('');
    const [editingCat, setEditingCat] = useState<string | null>(null);
    const [editCatName, setEditCatName] = useState('');
    const [editCatColor, setEditCatColor] = useState('');
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const handleAddCategory = async () => {
        if (!newCatName.trim()) return;
        try {
            await createCategory.mutateAsync({ name: newCatName.trim(), color: newCatColor });
            setNewCatName('');
            toast.success('Category created');
        } catch (error) {
            toast.error(apiErrorMessage(error, 'Failed to create category'));
        }
    };

    const handleUpdateCategory = async (catId: string) => {
        try {
            await updateCategory.mutateAsync({ id: catId, name: editCatName, color: editCatColor });
            setEditingCat(null);
            toast.success('Category updated');
        } catch (error) {
            toast.error(apiErrorMessage(error, 'Failed to update category'));
        }
    };

    const handleDeleteCategory = async (cat: SkillCategory) => {
        const n = cat.skills.length;
        if (!await confirm({ title: 'Delete Skill Category', description: `Delete skill category "${cat.name}"${n ? ` and its ${n} ${pluralize(n, 'skill')}` : ''}? This cannot be undone.`, confirmLabel: 'Delete' })) return;
        try {
            await deleteCategory.mutateAsync(cat.id);
            toast.success('Category deleted');
        } catch (error) {
            toast.error(apiErrorMessage(error, 'Failed to delete category'));
        }
    };

    const handleAddSkill = async (categoryId: string) => {
        if (!newSkillName.trim()) return;
        try {
            await createSkill.mutateAsync({ category_id: categoryId, name: newSkillName.trim() });
            setNewSkillName('');
            setNewSkillCatId('');
            toast.success('Skill created');
        } catch (error) {
            toast.error(apiErrorMessage(error, 'Failed to create skill'));
        }
    };

    const handleDeleteSkill = async (skill: Skill) => {
        if (!await confirm({ title: 'Delete Skill', description: `Delete skill "${skill.name}"? This cannot be undone.`, confirmLabel: 'Delete' })) return;
        try {
            await deleteSkill.mutateAsync(skill.id);
            toast.success('Skill deleted');
        } catch (error) {
            toast.error(apiErrorMessage(error, 'Failed to delete skill'));
        }
    };

    const handleSeed = async () => {
        try {
            await seedSkills.mutateAsync();
            toast.success('Default skills seeded');
        } catch (error) {
            toast.error(apiErrorMessage(error, 'Failed to seed skills'));
        }
    };

    if (isError) {
        return <QueryError title="Couldn't load the skill categories" error={error} onRetry={() => { void refetch(); }} />;
    }

    if (isLoading) {
        return (
            <div className="flex justify-center py-12">
                <Spinner size="xl" className="text-pink-400" />
            </div>
        );
    }

    return (
        <div className="space-y-6">
            {/* Header */}
            <div className="flex items-center justify-between">
                <div>
                    <h2 className="text-xl font-bold text-white flex items-center gap-2">
                        <Radar className="h-5 w-5 text-pink-400" />
                        Skills Configuration
                    </h2>
                    <p className="text-sm text-slate-400 mt-1">
                        Configure skill categories and individual skills that operators can add to their profiles.
                    </p>
                </div>
                {categories.length === 0 && canManageCategories && (
                    <Button
                        onClick={handleSeed}
                        disabled={seedSkills.isPending}
                        className="bg-pink-600 hover:bg-pink-700 text-white gap-2"
                    >
                        {seedSkills.isPending ? <Spinner /> : <Radar className="h-4 w-4" />}
                        Seed Default Skills
                    </Button>
                )}
            </div>

            {!canManageCategories && !canCreateSkill && !canDeleteSkill && <ReadOnlyNotice />}

            {/* Add Category */}
            {canManageCategories && (
            <Card className="border-slate-800 bg-slate-900/50">
                <CardContent className="pt-4">
                    <div className="flex items-center gap-3">
                        <Input
                            placeholder="New category name…"
                            value={newCatName}
                            onChange={(e) => setNewCatName(e.target.value)}
                            className="bg-slate-800 border-slate-700 text-white flex-1"
                            onKeyDown={(e) => e.key === 'Enter' && handleAddCategory()}
                        />
                        <input
                            type="color"
                            value={newCatColor}
                            onChange={(e) => setNewCatColor(e.target.value)}
                            className="w-9 h-9 rounded-md border border-slate-700 bg-transparent cursor-pointer"
                        />
                        <Button
                            onClick={handleAddCategory}
                            disabled={!newCatName.trim() || createCategory.isPending}
                            className="bg-pink-600 hover:bg-pink-700 gap-1"
                            size="sm"
                        >
                            <Plus className="h-4 w-4" />
                            Add Category
                        </Button>
                    </div>
                </CardContent>
            </Card>
            )}

            {/* Categories */}
            {categories.map((cat) => (
                <Card key={cat.id} className="border-slate-800 bg-slate-900/50">
                    <CardHeader className="pb-3">
                        <div className="flex items-center justify-between">
                            {editingCat === cat.id ? (
                                <div className="flex items-center gap-2 flex-1">
                                    <input
                                        type="color"
                                        value={editCatColor}
                                        onChange={(e) => setEditCatColor(e.target.value)}
                                        className="w-8 h-8 rounded border border-slate-700 bg-transparent cursor-pointer"
                                    />
                                    <Input
                                        value={editCatName}
                                        onChange={(e) => setEditCatName(e.target.value)}
                                        className="bg-slate-800 border-slate-700 text-white flex-1 h-8"
                                        onKeyDown={(e) => e.key === 'Enter' && handleUpdateCategory(cat.id)}
                                    />
                                    <Button aria-label="Save category" size="sm" variant="ghost" onClick={() => handleUpdateCategory(cat.id)} className="text-green-400 h-8">
                                        <Check className="h-4 w-4" />
                                    </Button>
                                    <Button aria-label="Cancel" size="sm" variant="ghost" onClick={() => setEditingCat(null)} className="text-slate-400 h-8">
                                        <XCircle className="h-4 w-4" />
                                    </Button>
                                </div>
                            ) : (
                                <>
                                    <CardTitle className="text-white text-base flex items-center gap-2">
                                        <div className="w-3 h-3 rounded-full" style={{ backgroundColor: cat.color || '#6366f1' }} />
                                        {cat.name}
                                        <Badge variant="outline" className="text-[10px] text-slate-500 border-slate-700">
                                            {cat.skills.length} skills
                                        </Badge>
                                    </CardTitle>
                                    {canManageCategories && (
                                    <div className="flex items-center gap-1">
                                        <Button aria-label="Edit category"
                                            size="sm"
                                            variant="ghost"
                                            onClick={() => { setEditingCat(cat.id); setEditCatName(cat.name); setEditCatColor(cat.color || '#6366f1'); }}
                                            className="text-slate-500 hover:text-white h-7"
                                        >
                                            <Pencil className="h-3.5 w-3.5" />
                                        </Button>
                                        <Button aria-label="Delete category"
                                            size="sm"
                                            variant="ghost"
                                            onClick={() => handleDeleteCategory(cat)}
                                            className="text-slate-500 hover:text-red-400 h-7"
                                        >
                                            <Trash2 className="h-3.5 w-3.5" />
                                        </Button>
                                    </div>
                                    )}
                                </>
                            )}
                        </div>
                    </CardHeader>
                    <CardContent className="space-y-1">
                        {cat.skills.map((skill) => (
                            <div
                                key={skill.id}
                                className="flex items-center justify-between py-2 px-3 rounded-lg hover:bg-slate-800/40 transition-colors group"
                            >
                                <span className="text-sm text-white">{skill.name}</span>
                                {canDeleteSkill && (
                                <Button aria-label="Delete skill"
                                    size="sm"
                                    variant="ghost"
                                    onClick={() => handleDeleteSkill(skill)}
                                    className="text-slate-600 hover:text-red-400 h-6 opacity-0 group-hover:opacity-100 transition-opacity"
                                >
                                    <Trash2 className="h-3 w-3" />
                                </Button>
                                )}
                            </div>
                        ))}

                        {/* Add skill inline */}
                        {newSkillCatId === cat.id ? (
                            <div className="flex items-center gap-2 pt-2">
                                <Input
                                    placeholder="New skill name…"
                                    value={newSkillName}
                                    onChange={(e) => setNewSkillName(e.target.value)}
                                    className="bg-slate-800 border-slate-700 text-white h-8 text-sm flex-1"
                                    autoFocus
                                    onKeyDown={(e) => {
                                        if (e.key === 'Enter') handleAddSkill(cat.id);
                                        if (e.key === 'Escape') { setNewSkillCatId(''); setNewSkillName(''); }
                                    }}
                                />
                                <Button size="sm" className="bg-pink-600 hover:bg-pink-700 h-8" onClick={() => handleAddSkill(cat.id)}>
                                    Add
                                </Button>
                                <Button size="sm" variant="ghost" className="h-8 text-slate-400" onClick={() => { setNewSkillCatId(''); setNewSkillName(''); }}>
                                    Cancel
                                </Button>
                            </div>
                        ) : canCreateSkill && (
                            <button
                                onClick={() => setNewSkillCatId(cat.id)}
                                className="w-full flex items-center gap-2 py-2 px-3 rounded-lg text-sm text-slate-600 hover:text-pink-400 hover:bg-slate-800/40 transition-colors"
                            >
                                <Plus className="h-3.5 w-3.5" />
                                Add Skill
                            </button>
                        )}
                    </CardContent>
                </Card>
            ))}

            {categories.length === 0 && (
                <Card className="border-slate-800 bg-slate-900/50 border-dashed">
                    <CardContent className="py-12 text-center">
                        <Radar className="h-12 w-12 text-slate-700 mx-auto mb-3" />
                        <p className="text-slate-400">No skill categories configured.</p>
                        {canManageCategories && <p className="text-xs text-slate-600 mt-1">Use "Seed Default Skills" to get started quickly, or add categories manually above.</p>}
                    </CardContent>
                </Card>
            )}
            <ConfirmDialog />
        </div>
    );
}
