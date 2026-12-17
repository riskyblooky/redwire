'use client';

import { useDebounce } from '@/lib/hooks/use-debounce';
import { useState, useMemo, useEffect } from 'react';
import {
    Dialog,
    DialogContent,
    DialogHeader,
    DialogTitle,
    DialogFooter,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import {
    Search,
    Bug,
    Target,
    Server,
    Key,
    Trash2,
    CheckCircle,
    Radar,
    Link2,
} from 'lucide-react';
import { useFindings } from '@/lib/hooks/use-findings';
import { useTestCases } from '@/lib/hooks/use-testcases';
import { useAssets } from '@/lib/hooks/use-assets';
import { useVaultItems } from '@/lib/hooks/use-vault';
import { useCleanupArtifacts } from '@/lib/hooks/use-cleanup-artifacts';
import { useIntelItems, useLinkIntel, useUnlinkIntel, useIntelByEntity } from '@/lib/hooks/use-intel';
import { useInfraItems, useLinkInfra, useUnlinkInfra, useInfraByEntity } from '@/lib/hooks/use-infra';
import { toast } from 'sonner';
import { apiErrorMessage } from '@/lib/api';
import { diffLinkSelection } from '@/lib/link-diff';
import { useEngagementAccess, useGlobalPermissionsQuery } from '@/lib/hooks/use-permissions';
import { useAuthStore } from '@/stores/auth-store';
import { Spinner } from '@/components/ui/spinner';

export type EntityType = 'finding' | 'testcase' | 'asset' | 'vault_item' | 'cleanup_artifact';
export type LinkResourceType = 'findings' | 'testcases' | 'assets' | 'vault_items' | 'cleanup_artifacts' | 'intel' | 'infra';

const ALL_TABS: { key: LinkResourceType; label: string; icon: React.ElementType; color: string; selectedBg: string; selectedBorder: string }[] = [
    { key: 'findings',  label: 'Findings',    icon: Bug,    color: 'text-red-400',     selectedBg: 'bg-red-500',     selectedBorder: 'border-red-500/30 bg-red-500/5'     },
    { key: 'testcases', label: 'Test Cases',  icon: Target, color: 'text-primary',  selectedBg: 'bg-primary',  selectedBorder: 'border-primary/30 bg-primary/5'},
    { key: 'assets',    label: 'Assets',      icon: Server, color: 'text-blue-400',    selectedBg: 'bg-blue-500',    selectedBorder: 'border-blue-500/30 bg-blue-500/5'   },
    { key: 'vault_items', label: 'Vault',       icon: Key,    color: 'text-amber-400',   selectedBg: 'bg-amber-500',   selectedBorder: 'border-amber-500/30 bg-amber-500/5' },
    { key: 'cleanup_artifacts', label: 'Cleanup',     icon: Trash2, color: 'text-emerald-400', selectedBg: 'bg-emerald-500', selectedBorder: 'border-emerald-500/30 bg-emerald-500/5'},
    { key: 'intel',     label: 'Intel',       icon: Radar,  color: 'text-cyan-400',    selectedBg: 'bg-cyan-500',    selectedBorder: 'border-cyan-500/30 bg-cyan-500/5'   },
    { key: 'infra',     label: 'Infra',       icon: Server, color: 'text-teal-400',    selectedBg: 'bg-teal-500',    selectedBorder: 'border-teal-500/30 bg-teal-500/5'   },
];

const EXCLUDED_TABS: Record<EntityType, LinkResourceType[]> = {
    finding:  ['findings'],
    testcase: ['testcases'],
    asset:    ['assets', 'intel', 'infra'],  // intel/infra API doesn't support asset entity type
    vault_item:       ['vault_items', 'intel', 'infra', 'cleanup_artifacts'],   // vault items link to findings/testcases/assets only
    cleanup_artifact: ['cleanup_artifacts', 'intel', 'infra', 'vault_items'],   // cleanup artifacts link to findings/testcases/assets only
};

const intelTypeColors: Record<string, string> = {
    CVE: 'bg-red-500/15 text-red-400 border-red-500/30',
    ADVISORY: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    ARTICLE: 'bg-blue-500/15 text-blue-400 border-blue-500/30',
    EXPLOIT: 'bg-orange-500/15 text-orange-400 border-orange-500/30',
    ZINE: 'bg-purple-500/15 text-purple-400 border-purple-500/30',
    OTHER: 'bg-slate-500/15 text-slate-400 border-slate-500/30',
};

export interface LinkedIdMap {
    findings:  Set<string>;
    testcases: Set<string>;
    assets:    Set<string>;
    vault_items:       Set<string>;
    cleanup_artifacts: Set<string>;
    intel:     Set<string>;
    infra:     Set<string>;
}

interface LinkEntityDialogProps {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    engagementId: string;
    entityType: EntityType;
    entityId: string;
    entityName: string;
    linkedIds: LinkedIdMap;
    onLink: (type: LinkResourceType, id: string) => Promise<void>;
    onUnlink: (type: LinkResourceType, id: string) => Promise<void>;
    /** Optional whitelist of resource tabs to show. When provided, replaces
     *  the default EXCLUDED_TABS behavior — only tabs in this list render. */
    allowedTypes?: LinkResourceType[];
}

/** The view permission each link type's list needs. Intel and infra are
 *  global; the rest are permissions on the engagement. */
const LINK_TYPE_PERMISSION: Record<LinkResourceType, { permission: string; global?: boolean }> = {
    findings:  { permission: 'finding_view' },
    testcases: { permission: 'testcase_view' },
    assets:    { permission: 'asset_view' },
    vault_items:       { permission: 'vault_view' },
    cleanup_artifacts: { permission: 'cleanup_view' },
    intel:     { permission: 'intel_view', global: true },
    infra:     { permission: 'infra_view', global: true },
};

/**
 * Mounted (closed) once per row on several tabs and detail sheets; the body
 * loads up to seven lists, so it only exists while open. It also waits for
 * the caller's permissions: the types they can't view are left out from the
 * first render, and never flip in afterwards (a type appearing after its
 * selection was seeded empty would unlink everything on Apply).
 */
export function LinkEntityDialog(props: LinkEntityDialogProps) {
    return props.open ? <LinkEntityDialogGate {...props} /> : null;
}

function LinkEntityDialogGate(props: LinkEntityDialogProps) {
    const access = useEngagementAccess(props.engagementId);
    const user = useAuthStore((st) => st.user);
    const globalQ = useGlobalPermissionsQuery();
    const allGlobal = !!user?.holds_every_global_permission;
    if (!access.ready || !(allGlobal || globalQ.isSuccess || globalQ.isError)) return null;
    const globalPerms = globalQ.data ?? [];
    const hiddenTypes = ALL_TABS.map((t) => t.key).filter((k) => {
        const { permission, global } = LINK_TYPE_PERMISSION[k];
        return global ? !(allGlobal || globalPerms.includes(permission)) : !access.can(permission);
    });
    return <LinkEntityDialogBody {...props} hiddenTypes={hiddenTypes} />;
}

function LinkEntityDialogBody({
    open,
    onOpenChange,
    engagementId,
    entityType,
    entityId,
    entityName,
    linkedIds,
    onLink,
    onUnlink,
    allowedTypes,
    hiddenTypes,
}: LinkEntityDialogProps & { hiddenTypes: LinkResourceType[] }) {
    const excluded = [
        ...(allowedTypes
            ? ALL_TABS.map(t => t.key).filter(k => !allowedTypes.includes(k))
            : EXCLUDED_TABS[entityType]),
        ...hiddenTypes,
    ];
    const shown = (type: LinkResourceType) => !excluded.includes(type);
    const TABS = ALL_TABS.filter(t => !excluded.includes(t.key));

    const [activeTab, setActiveTab] = useState<LinkResourceType>(TABS[0]?.key ?? 'findings');
    const [search, setSearch] = useState('');
    // Intel and infra are global and can be long: search them on the server
    // (a client-side filter over the first 200 couldn't find the rest).
    const pickerSearch = useDebounce(search.trim(), 250);
    const [selectionMap, setSelectionMap] = useState<Record<LinkResourceType, Set<string>>>({
        findings: new Set(), testcases: new Set(), assets: new Set(),
        vault_items: new Set(), cleanup_artifacts: new Set(), intel: new Set(), infra: new Set(),
    });
    const [lastClickedIndex, setLastClickedIndex] = useState<number | null>(null);
    const [isApplying, setIsApplying] = useState(false);

    // Data hooks
    // Only the lists of the types on show (the rest would load for nothing,
    // or 403 for a type the caller can't view).
    const { data: findings = [] } = useFindings({ engagement_id: engagementId }, shown('findings'));
    const { data: testcases = [] } = useTestCases(engagementId, shown('testcases'));
    const { data: assets = [] } = useAssets({ engagementId, enabled: shown('assets') });
    const { data: vaultItems = [] } = useVaultItems(engagementId, shown('vault_items'));
    const { data: cleanupArtifacts = [] } = useCleanupArtifacts(engagementId, shown('cleanup_artifacts'));
    const { data: intelData } = useIntelItems({ limit: 200, q: pickerSearch || undefined }, shown('intel'));
    const intelItems = useMemo(() => intelData?.items ?? [], [intelData?.items]);
    // intel/infra hooks only support 'finding' | 'testcase' | 'note'.
    // For other entity types (asset/vault/cleanup) intel+infra are excluded
    // anyway via EXCLUDED_TABS, so we pass a compat-default to satisfy the
    // hook signature without firing real fetches (entityId is empty).
    const intelInfraCompat = (entityType === 'finding' || entityType === 'testcase')
        ? entityType
        : 'finding';
    // Gate on `open` too: this dialog is mounted once per row (closed), so an
    // ungated entityId would fire /intel/by-entity + /infra/by-entity for every
    // row on the tab (the N+1 "by-entity spam"). Empty id → hooks stay disabled
    // until the dialog is actually opened for one entity.
    const intelInfraId = (open && (entityType === 'finding' || entityType === 'testcase')) ? entityId : '';
    const intelLinksId = shown('intel') ? intelInfraId : '';
    const infraLinksId = shown('infra') ? intelInfraId : '';
    const intelLinksQ = useIntelByEntity(intelInfraCompat, intelLinksId);
    const linkedIntelItems = useMemo(() => intelLinksQ.data ?? [], [intelLinksQ.data]);
    const linkIntel = useLinkIntel();
    const unlinkIntel = useUnlinkIntel();
    const { data: infraData } = useInfraItems({ limit: 200, q: pickerSearch || undefined }, shown('infra'));
    const infraItems = useMemo(() => infraData?.items ?? [], [infraData?.items]);
    const infraLinksQ = useInfraByEntity(intelInfraCompat, infraLinksId);
    const linkedInfraItems = useMemo(() => infraLinksQ.data ?? [], [infraLinksQ.data]);
    // The intel/infra link lists load after the dialog opens. Until each has
    // settled, its baseline is unknown: seeding the selection from the empty
    // placeholder and applying would unlink every existing link. A failed
    // load is never treated as "no links" — that type is skipped on Apply.
    const intelSettled = excluded.includes('intel') || !intelInfraId || intelLinksQ.isError
        || (intelLinksQ.isSuccess && !intelLinksQ.isFetching);
    const infraSettled = excluded.includes('infra') || !intelInfraId || infraLinksQ.isError
        || (infraLinksQ.isSuccess && !infraLinksQ.isFetching);
    const [seeded, setSeeded] = useState({ intel: false, infra: false });
    const linkInfra = useLinkInfra();
    const unlinkInfra = useUnlinkInfra();

    // Normalize items for each tab
    const items = useMemo(() => {
        const term = search.toLowerCase();
        const filter = (list: { id: string; label: string; sub?: string }[]) =>
            list.filter(i => i.label.toLowerCase().includes(term));

        return {
            findings:  filter(findings.map(f => ({ id: f.id, label: f.title, sub: f.severity }))),
            testcases: filter(testcases.map(t => ({ id: t.id, label: t.title, sub: t.category || undefined }))),
            assets:    filter(assets.map(a => ({ id: a.id, label: a.name, sub: a.asset_type }))),
            vault_items:       filter(vaultItems.map(v => ({ id: v.id, label: v.name, sub: v.item_type }))),
            cleanup_artifacts: filter(cleanupArtifacts.map(c => ({ id: c.id, label: c.title, sub: c.artifact_type }))),
            intel:     filter(intelItems.map(i => ({ id: i.id, label: i.title, sub: i.cve_id || i.item_type }))),
            infra:     filter(infraItems.map(i => ({ id: i.id, label: i.name, sub: i.infra_type }))),
        };
    }, [findings, testcases, assets, vaultItems, cleanupArtifacts, intelItems, infraItems, search]);

    // Pre-populate selections when opening
    useEffect(() => {
        if (open) {
            setSelectionMap({
                findings:  new Set(linkedIds.findings),
                testcases: new Set(linkedIds.testcases),
                assets:    new Set(linkedIds.assets),
                vault_items:       new Set(linkedIds.vault_items),
                cleanup_artifacts: new Set(linkedIds.cleanup_artifacts),
                intel:     new Set(),
                infra:     new Set(),
            });
            setSeeded({ intel: false, infra: false });
            setLastClickedIndex(null);
        }
    }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

    useEffect(() => {
        if (!open || seeded.intel || !intelSettled) return;
        setSelectionMap(prev => ({ ...prev, intel: new Set(linkedIntelItems.map(i => i.id)) }));
        setSeeded(prev => ({ ...prev, intel: true }));
    }, [open, seeded.intel, intelSettled, linkedIntelItems]);

    useEffect(() => {
        if (!open || seeded.infra || !infraSettled) return;
        setSelectionMap(prev => ({ ...prev, infra: new Set(linkedInfraItems.map(i => i.id)) }));
        setSeeded(prev => ({ ...prev, infra: true }));
    }, [open, seeded.infra, infraSettled, linkedInfraItems]);

    const linksReady = seeded.intel && seeded.infra;

    const handleSwitchTab = (tab: LinkResourceType) => {
        setActiveTab(tab);
        setSearch('');
        setLastClickedIndex(null);
    };

    const handleOpenChange = (v: boolean) => {
        if (!v) { setSearch(''); setActiveTab(TABS[0]?.key ?? 'findings'); }
        onOpenChange(v);
    };

    const handleToggleSelect = (itemId: string, index: number, shiftKey: boolean, filteredItems: { id: string }[]) => {
        if ((activeTab === 'intel' || activeTab === 'infra') && !seeded[activeTab]) return;
        setSelectionMap(prev => {
            const currentSet = new Set(prev[activeTab]);
            if (shiftKey && lastClickedIndex !== null) {
                const start = Math.min(lastClickedIndex, index);
                const end = Math.max(lastClickedIndex, index);
                const shouldSelect = !currentSet.has(itemId);
                for (let i = start; i <= end; i++) {
                    if (filteredItems[i]) {
                        if (shouldSelect) currentSet.add(filteredItems[i].id);
                        else currentSet.delete(filteredItems[i].id);
                    }
                }
            } else {
                if (currentSet.has(itemId)) currentSet.delete(itemId);
                else currentSet.add(itemId);
            }
            return { ...prev, [activeTab]: currentSet };
        });
        setLastClickedIndex(index);
    };

    const handleApply = async () => {
        setIsApplying(true);
        let linked = 0, unlinked = 0, errors = 0;
        let firstError: unknown = null;

        // Standard types
        const standardTypes: LinkResourceType[] = ['findings', 'testcases', 'assets', 'vault_items', 'cleanup_artifacts'];
        for (const type of standardTypes) {
            if (excluded.includes(type)) continue;
            const currentlyLinked = linkedIds[type];
            const selected = selectionMap[type];
            const { toLink, toUnlink } = diffLinkSelection(currentlyLinked, selected);
            for (const resourceId of toLink) {
                try { await onLink(type, resourceId); linked++; } catch (e) { errors++; firstError ??= e; }
            }
            for (const resourceId of toUnlink) {
                try { await onUnlink(type, resourceId); unlinked++; } catch (e) { errors++; firstError ??= e; }
            }
        }

        // Intel
        if (intelLinksQ.isError && !excluded.includes('intel')) errors++;
        if (!excluded.includes('intel') && !intelLinksQ.isError) {
            const currentLinkedIntel = new Set(linkedIntelItems.map(i => i.id));
            const intelDiff = diffLinkSelection(currentLinkedIntel, selectionMap.intel);
            for (const itemId of intelDiff.toLink) {
                try { await linkIntel.mutateAsync({ itemId, entityType, entityId }); linked++; } catch (e) { errors++; firstError ??= e; }
            }
            for (const itemId of intelDiff.toUnlink) {
                try { await unlinkIntel.mutateAsync({ itemId, entityType, entityId }); unlinked++; } catch (e) { errors++; firstError ??= e; }
            }
        }

        // Infra
        if (infraLinksQ.isError && !excluded.includes('infra')) errors++;
        if (!excluded.includes('infra') && !infraLinksQ.isError) {
            const currentLinkedInfra = new Set(linkedInfraItems.map(i => i.id));
            const infraDiff = diffLinkSelection(currentLinkedInfra, selectionMap.infra);
            for (const itemId of infraDiff.toLink) {
                try { await linkInfra.mutateAsync({ itemId, entityType, entityId }); linked++; } catch (e) { errors++; firstError ??= e; }
            }
            for (const itemId of infraDiff.toUnlink) {
                try { await unlinkInfra.mutateAsync({ itemId, entityType, entityId }); unlinked++; } catch (e) { errors++; firstError ??= e; }
            }
        }

        const parts: string[] = [];
        if (linked > 0) parts.push(`${linked} linked`);
        if (unlinked > 0) parts.push(`${unlinked} unlinked`);
        setIsApplying(false);
        if (errors > 0) {
            // Partial failure isn't success: say so, with the server's reason,
            // and keep the dialog open (what did apply is already saved).
            parts.push(`${errors} failed`);
            toast.error(`Links: ${parts.join(', ')}`, {
                description: firstError ? apiErrorMessage(firstError, 'A link could not be saved.') : undefined,
            });
            return;
        }
        if (parts.length > 0) toast.success(`Links: ${parts.join(', ')}`);
        else toast.info('No changes to apply');
        onOpenChange(false);
    };

    const currentItems = items[activeTab] ?? [];
    const activeTabConfig = TABS.find(t => t.key === activeTab) ?? TABS[0];
    const ActiveIcon = activeTabConfig?.icon ?? Bug;
    const totalSelected = Object.values(selectionMap).reduce((sum, set) => sum + set.size, 0);

    return (
        <Dialog open={open} onOpenChange={handleOpenChange}>
            <DialogContent className="bg-slate-900 border-slate-800 text-white sm:max-w-[740px] p-0 gap-0 overflow-hidden max-h-[80vh] flex flex-col">
                <DialogHeader className="px-4 pt-4 pb-3 border-b border-slate-800/60">
                    <DialogTitle className="text-base font-semibold flex items-center gap-2">
                        <Link2 className="h-4 w-4 text-indigo-400" />
                        Link Items to &ldquo;{entityName}&rdquo;
                    </DialogTitle>
                    <p className="text-xs text-slate-500 mt-0.5">
                        Select items to link. Use <kbd className="px-1 py-0.5 bg-slate-700 rounded text-[10px] font-mono">Shift+Click</kbd> to select a range.
                    </p>
                </DialogHeader>

                {/* Tabs */}
                <div className="flex border-b border-slate-800/60 px-2 gap-0.5 overflow-x-auto" style={{ scrollbarWidth: 'none', msOverflowStyle: 'none' }}>
                    {TABS.map(tab => {
                        const Icon = tab.icon;
                        return (
                            <button
                                key={tab.key}
                                onClick={() => handleSwitchTab(tab.key)}
                                className={cn(
                                    "flex items-center gap-1.5 px-3 py-2 text-xs font-medium transition-all border-b-2 -mb-px shrink-0 whitespace-nowrap",
                                    activeTab === tab.key
                                        ? "border-indigo-400 text-indigo-300"
                                        : "border-transparent text-slate-500 hover:text-slate-300"
                                )}
                            >
                                <Icon className={cn("h-3.5 w-3.5", activeTab === tab.key ? tab.color : "")} />
                                {tab.label}
                                {selectionMap[tab.key].size > 0 && (
                                    <Badge className={cn("h-4 px-1 text-[9px] border-none",
                                        activeTab === tab.key ? 'bg-indigo-500/20 text-indigo-400' : 'bg-slate-700/50 text-slate-400')}>
                                        {selectionMap[tab.key].size}
                                    </Badge>
                                )}
                            </button>
                        );
                    })}
                </div>

                {/* Search */}
                <div className="px-4 py-2 border-b border-slate-800/40">
                    <div className="relative">
                        <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-500" />
                        <Input
                            value={search}
                            onChange={e => setSearch(e.target.value)}
                            placeholder={`Search ${activeTabConfig?.label.toLowerCase() ?? ''}…`}
                            className="h-8 text-xs pl-8 bg-slate-800/50 border-slate-700 focus:border-primary"
                        />
                    </div>
                </div>

                {/* Item list */}
                <div className="flex-1 overflow-y-auto min-h-0 px-3 py-2 space-y-0.5" style={{ maxHeight: '400px' }}>
                    {currentItems.length === 0 ? (
                        <div className="flex flex-col items-center justify-center py-10 text-slate-500">
                            <ActiveIcon className="h-8 w-8 mb-2 opacity-30" />
                            <p className="text-xs">{search ? 'No matching items' : 'No items available'}</p>
                        </div>
                    ) : (
                        currentItems.map((item, idx) => {
                            const isSelected = selectionMap[activeTab].has(item.id);
                            return (
                                <button
                                    key={item.id}
                                    onClick={(e) => handleToggleSelect(item.id, idx, e.shiftKey, currentItems)}
                                    className={cn(
                                        "w-full text-left px-3 py-2 rounded-md flex items-center gap-2.5 transition-all duration-100 select-none cursor-pointer",
                                        isSelected
                                            ? activeTabConfig.selectedBorder
                                            : "hover:bg-slate-800/70 border border-transparent",
                                    )}
                                >
                                    <div className={cn(
                                        "h-4 w-4 rounded border shrink-0 flex items-center justify-center transition-colors",
                                        isSelected ? `${activeTabConfig.selectedBg} border-transparent` : "border-slate-600 bg-slate-800"
                                    )}>
                                        {isSelected && <CheckCircle className="h-3 w-3 text-white" />}
                                    </div>
                                    <ActiveIcon className={cn("h-3.5 w-3.5 shrink-0", activeTabConfig.color)} />
                                    <span className={cn("text-sm truncate flex-1", isSelected ? "text-white" : "text-slate-300")}>
                                        {item.label}
                                    </span>
                                    {item.sub && (
                                        <Badge variant="secondary" className={cn(
                                            "text-[10px] h-4 px-1.5 shrink-0",
                                            activeTab === 'intel'
                                                ? (intelTypeColors[item.sub.toUpperCase()] || intelTypeColors.OTHER)
                                                : "bg-slate-800 text-slate-400 border-slate-700"
                                        )}>
                                            {item.sub}
                                        </Badge>
                                    )}
                                </button>
                            );
                        })
                    )}
                </div>

                {/* Footer */}
                <DialogFooter className="flex items-center justify-between sm:justify-between px-4 py-2 border-t border-slate-800/60">
                    <span className="text-xs text-slate-500">{totalSelected} selected across all types</span>
                    <div className="flex gap-2">
                        <Button variant="outline" className="border-slate-700 text-slate-400 hover:text-white" onClick={() => handleOpenChange(false)}>Cancel</Button>
                        <Button className="bg-primary hover:bg-primary/90 text-white" onClick={handleApply} disabled={isApplying || !linksReady}>
                            {isApplying ? <><Spinner className="mr-1" /> Applying…</>
                                : !linksReady ? <><Spinner className="mr-1" /> Loading links…</> : 'Apply All'}
                        </Button>
                    </div>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}
