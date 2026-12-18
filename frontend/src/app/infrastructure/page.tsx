/**
 * infrastructure/page.tsx — Infrastructure Registry Page
 *
 * Paginated, filterable card grid of red-team infrastructure items (VPS,
 * C2 servers, redirectors, proxies, jumpboxes, phishing hosts, etc.).
 *
 * Features:
 *  - Search by name, IP, or hostname with type and status dropdown filters.
 *  - `InfraCard` component: shows name, type badge (colour-coded), status
 *    badge (active/standby/decommissioned), IP, provider, and location.
 *  - `InfraDetailDialog`: read-only modal with all fields in a 2-column
 *    grid, notes section, linked entities (findings, test cases, notes)
 *    with inline unlink, and timestamps.
 *  - Create dialog: full form (name, type, status, IPs, hostname, provider,
 *    region, OS, point-of-presence, notes).
 *  - Permission-gated create/delete actions.
 *  - Pagination controls at the bottom (50 items per page).
 *  - Servers / Domains tabs (?tab=domains): domains live in
 *    components/infrastructure/domains-tab.tsx; both show engagement usage
 *    history (components/infrastructure/infra-usage-history.tsx).
 *  - Who is using what: each server / domain shows its current engagement
 *    and client ("Assigned (restricted)" for one the user can't view) or
 *    "Idle N days"; a summary strip (in use, idle, expiring, burned, monthly
 *    spend and idle spend) whose numbers filter the page.
 *  - Server lifecycle and cost: expiry / auto-renew, burned date and reason,
 *    cost per month / year / one-time; the detail lists the domains that
 *    point at the server.
 *  - Sort controls, a dense table view, and bulk status / burn / end
 *    assignment on selected rows (components/infrastructure/infra-bulk-bar.tsx).
 */
'use client';

import { Suspense, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { PageReminder } from '@/components/page-reminder';
import { SplitView, DetailShell, DetailHeader, DetailTitle } from '@/components/ui/split-detail';
import api, { apiErrorMessage } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { LinkedEntitiesList } from '@/components/ui/linked-entities-list';
import { CollapsibleSection } from '@/components/ui/collapsible-section';
import { MiniPager, usePagedRows } from '@/components/ui/mini-pager';
import { Input } from '@/components/ui/input';
import { FileDropzone, SelectedFileCard } from '@/components/ui/file-dropzone';
import { useUploadLimits } from '@/lib/hooks/use-upload-limits';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Card, CardContent } from '@/components/ui/card';
import {
    Dialog,
    DialogContent,
    DialogHeader,
    DialogTitle,
    DialogDescription,
} from '@/components/ui/dialog';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { Server, Plus, Search, Trash2, MapPin, Wifi, Globe, Monitor, Link2, Flame, CalendarClock, Wallet, type LucideIcon } from 'lucide-react';
import { toast } from 'sonner';
import {
    useInfraItems, useInfraItem, useCreateInfraItem, useUpdateInfraItem, useDeleteInfraItem, useUnlinkInfra,
    type CostPeriod, type InfraItem, type InfraServerDomainRef, type InfraStatus,
} from '@/lib/hooks/use-infra';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { useLiveInvalidate } from '@/lib/hooks/use-collaboration';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { type ParamSpec } from '@/lib/list-params';
import { ListPagination } from '@/components/ui/list-pagination';
import { cn, timeAgo, pluralize } from '@/lib/utils';
import { copyText } from '@/lib/clipboard';
import { activate } from '@/lib/a11y';
import { Tabs, TabsContent } from '@/components/ui/tabs';
import { SubTabsList, SubTabsTrigger } from '@/components/ui/sub-tabs';
import { DomainsTab, DomainStatusBadge, ExpiryCountdown } from '@/components/infrastructure/domains-tab';
import { InfraUsageHistory, formatDay } from '@/components/infrastructure/infra-usage-history';
import { InfraSummaryStrip, type StripFilter } from '@/components/infrastructure/infra-summary-strip';
import { InfraBulkBar } from '@/components/infrastructure/infra-bulk-bar';
import {
    CostBadge, CostFields, SelectAllCheckbox, SortSelect, UsageBadge, UsageSelect, ViewToggle, costAmountValue,
    costLabel, sortParams,
} from '@/components/infrastructure/infra-usage';
import { useInfraSettings } from '@/lib/hooks/use-infra-domains';
import { Switch } from '@/components/ui/switch';
import { Checkbox } from '@/components/ui/checkbox';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

// ── Constants ───────────────────────────────────────────────────

// Fallback colors for infra types when DB has a hex color
const typeColorMap: Record<string, string> = {
    VPS: 'bg-blue-500/10 text-blue-400 border-blue-500/30',
    C2: 'bg-red-500/10 text-red-400 border-red-500/30',
    REDIRECTOR: 'bg-amber-500/10 text-amber-400 border-amber-500/30',
    PROXY: 'bg-purple-500/10 text-purple-400 border-purple-500/30',
    PHISHING: 'bg-orange-500/10 text-orange-400 border-orange-500/30',
    JUMPBOX: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30',
    OTHER: 'bg-slate-500/10 text-slate-400 border-slate-500/30',
};
const defaultTypeColor = 'bg-slate-500/10 text-slate-400 border-slate-500/30';

const STATUS_OPTIONS: { value: InfraStatus; label: string; color: string; dot: string }[] = [
    { value: 'ACTIVE', label: 'Active', color: 'bg-emerald-500/10 text-emerald-400', dot: 'bg-emerald-400' },
    { value: 'STANDBY', label: 'Standby', color: 'bg-amber-500/10 text-amber-400', dot: 'bg-amber-400' },
    { value: 'BURNED', label: 'Burned', color: 'bg-red-500/10 text-red-400', dot: 'bg-red-400' },
    { value: 'EXPIRED', label: 'Expired', color: 'bg-slate-500/10 text-slate-400', dot: 'bg-slate-500' },
    { value: 'DECOMMISSIONED', label: 'Decommissioned', color: 'bg-slate-500/10 text-slate-500', dot: 'bg-slate-500' },
];
const BULK_STATUSES = STATUS_OPTIONS.map(({ value, label }) => ({ value, label }));

const getTypeColor = (t: string) => typeColorMap[t] || defaultTypeColor;
const getStatusConfig = (s: string) => STATUS_OPTIONS.find(x => x.value === s) || STATUS_OPTIONS[0];


// ── Infra Card ──────────────────────────────────────────────────

function InfraCard({ item, onView, onEdit, onDelete, canEdit, canDelete, selected, onSelect, currency, active }: {
    item: InfraItem;
    onView: () => void;
    onEdit: () => void;
    onDelete: () => void;
    canEdit: boolean;
    canDelete: boolean;
    /** Bulk selection (shown for infra_edit holders). */
    selected?: boolean;
    /** Open in the detail pane. */
    active?: boolean;
    onSelect?: (on: boolean) => void;
    currency?: string;
}) {
    const typeColor = getTypeColor(item.infra_type);
    const statusConf = getStatusConfig(item.status);

    return (
        <Card
            className={cn('border-slate-800 bg-slate-900/50 hover:bg-slate-900/80 hover:border-slate-700 transition-all cursor-pointer group',
                active && 'border-primary/60 bg-primary/5 hover:border-primary/60')}
            aria-current={active || undefined}
            {...activate(onView)}
        >
            <CardContent className="p-4">
                <div className="flex items-start justify-between gap-3">
                    <div className="flex items-start gap-3 min-w-0 flex-1">
                        {onSelect && (
                            <div className="pt-2" onClick={e => e.stopPropagation()} onKeyDown={e => e.stopPropagation()}>
                                <Checkbox aria-label={`Select ${item.name}`} checked={!!selected} onCheckedChange={c => onSelect(!!c)} />
                            </div>
                        )}
                        <div className="p-2 rounded-lg bg-teal-500/10 border border-teal-500/20 shrink-0">
                            {item.status === 'BURNED' ? <Flame className="h-4 w-4 text-red-400" /> : <Server className="h-4 w-4 text-teal-400" />}
                        </div>
                        <div className="min-w-0 flex-1">
                            <h3 className="text-sm font-bold text-white truncate" title={item.name}>{item.name}</h3>
                            <div className="flex items-center gap-2 mt-1 flex-wrap">
                                <Badge className={cn('text-[10px] px-1.5 py-0.5 leading-none border-none', typeColor)}>
                                    {item.infra_type}
                                </Badge>
                                <Badge className={cn('text-[10px] px-1.5 py-0.5 leading-none border-none flex items-center gap-1', statusConf.color)}>
                                    <span className={cn('h-1.5 w-1.5 rounded-full', statusConf.dot)} />
                                    {statusConf.label}
                                </Badge>
                                <ExpiryCountdown domain={item} />
                                <span className="text-xs"><UsageBadge usage={item.usage} /></span>
                            </div>
                            <div className="flex items-center gap-3 mt-2 text-xs text-slate-500 flex-wrap">
                                <CostBadge item={item} currency={currency} />
                                {item.ip_address && (
                                    <span className="flex items-center gap-1 font-mono">
                                        <Wifi className="h-3 w-3" />
                                        {item.ip_address}
                                    </span>
                                )}
                                {item.provider && (
                                    <span className="flex items-center gap-1">
                                        <Globe className="h-3 w-3" />
                                        {item.provider}
                                    </span>
                                )}
                                {item.point_of_presence && (
                                    <span className="flex items-center gap-1">
                                        <MapPin className="h-3 w-3" />
                                        {item.point_of_presence}
                                    </span>
                                )}
                            </div>
                        </div>
                    </div>
                    <div className="flex items-center gap-0.5 shrink-0">
                        {canEdit && (
                            <Button aria-label="Edit"
                                variant="ghost"
                                size="icon"
                                className="h-7 w-7 text-slate-700 hover:text-white opacity-0 group-hover:opacity-100 transition-opacity"
                                onClick={e => { e.stopPropagation(); onEdit(); }}
                                title="Edit"
                            >
                                <Pencil className="h-3.5 w-3.5" />
                            </Button>
                        )}
                        {canDelete && (
                            <Button aria-label="Delete"
                                variant="ghost"
                                size="icon"
                                className="h-7 w-7 text-slate-700 hover:text-red-400 opacity-0 group-hover:opacity-100 transition-opacity"
                                onClick={e => { e.stopPropagation(); onDelete(); }}
                                title="Delete"
                            >
                                <Trash2 className="h-3.5 w-3.5" />
                            </Button>
                        )}
                    </div>
                </div>
            </CardContent>
        </Card>
    );
}

// ── Imports added for vault ─────────────────────────────────────
import {
    useInfraVault,
    useInfraVaultAccessCheck,
    useInfraVaultAccessList,
    useCreateInfraVaultItem,
    useUploadInfraVaultFile,
    useUpdateInfraVaultItem,
    useDeleteInfraVaultItem,
    useGrantInfraVaultAccess,
    useRevokeInfraVaultAccess,
    type InfraVaultItem as IVaultItem,
    type InfraVaultSecret,
    revealInfraVaultSecret,
} from '@/lib/hooks/use-infra-vault';
import { useUsers } from '@/lib/hooks/use-users';
import {
    Lock, Key, Shield, FileText, Eye, EyeOff, Copy, Download, ShieldCheck, UserPlus, X, ChevronDown, ChevronUp,
    AlertTriangle, Save, Pencil,
} from 'lucide-react';
import { Separator } from '@/components/ui/separator';
import { usePasswordBreachWarning } from '@/lib/hooks/use-wordlist';
import { downloadBlob } from '@/lib/download';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import { InfraListSkeleton } from '@/components/infrastructure/infra-list-skeleton';
import { LoadSwap } from '@/components/ui/load-swap';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';

// Bloom filter password warning component
function PasswordWarning({ password }: { password: string }) {
    const { data } = usePasswordBreachWarning(password);
    if (!data?.found) return null;
    return (
        <div className="flex items-center gap-1.5 mt-1 text-[10px] text-red-400 animate-in fade-in">
            <AlertTriangle className="h-3 w-3 shrink-0" />
            <span>This password was found in an uploaded wordlist — consider using a stronger one.</span>
        </div>
    );
}

const VAULT_TYPE_CONFIG: Record<string, { icon: LucideIcon; label: string; color: string }> = {
    CREDENTIAL: { icon: Lock, label: 'Credential', color: 'text-amber-400' },
    KEY: { icon: Key, label: 'SSH Key / Secret', color: 'text-purple-400' },
    NOTE: { icon: Shield, label: 'Secure Note', color: 'text-emerald-400' },
    FILE: { icon: FileText, label: 'File', color: 'text-cyan-400' },
};

/** The domains pointing at a server: collapsed, 10 a page. */
function ServerDomainsSection({ domains, onNavigate }: {
    domains: InfraServerDomainRef[];
    onNavigate: () => void;
}) {
    const { rows, pager } = usePagedRows(domains, 10);
    return (
        <CollapsibleSection icon={Globe} iconColor="text-primary" title="Domains pointing here" count={domains.length} defaultOpen={false}>
            {domains.length === 0 ? (
                <p className="text-xs text-slate-500 italic">No tracked domain points at this server.</p>
            ) : (
                <div className="space-y-1">
                    {rows.map(d => (
                        <Link key={d.id} href={`/infrastructure?tab=domains&q=${encodeURIComponent(d.name)}`} onClick={onNavigate}
                            className="flex items-center gap-3 text-xs bg-slate-950/50 rounded border border-slate-800 px-2.5 py-1.5 hover:border-slate-700">
                            <span className="font-mono text-slate-200 truncate">{d.name}</span>
                            <DomainStatusBadge status={d.status} />
                            <span className="ml-auto"><ExpiryCountdown domain={d} /></span>
                        </Link>
                    ))}
                    <MiniPager {...pager} />
                </div>
            )}
        </CollapsibleSection>
    );
}

// ── Detail Dialog ───────────────────────────────────────────────

function InfraDetailDialog({ itemId, onClose }: { itemId: string; onClose: () => void }) {
    const uploadLimits = useUploadLimits();
    const itemQuery = useInfraItem(itemId);
    const { data: item, isLoading } = itemQuery;
    const { data: infraSettings } = useInfraSettings();
    const unlinkInfra = useUnlinkInfra();

    // Vault state
    const { data: accessCheck } = useInfraVaultAccessCheck(itemId);
    const vaultQuery = useInfraVault(itemId);
    const { data: vaultItems = [], isLoading: vaultLoading } = vaultQuery;
    const { data: vaultAccess = [] } = useInfraVaultAccessList(itemId);
    const { data: allUsers = [] } = useUsers();
    const createVault = useCreateInfraVaultItem();
    const uploadVaultFile = useUploadInfraVaultFile();
    const deleteVault = useDeleteInfraVaultItem();
    const grantAccess = useGrantInfraVaultAccess();
    const revokeAccess = useRevokeInfraVaultAccess();
    const { confirm, ConfirmDialog: VaultConfirm } = useConfirmDialog();

    const updateVault = useUpdateInfraVaultItem();

    const [vaultOpen, setVaultOpen] = useState(true);
    const [accessOpen, setAccessOpen] = useState(false);
    const [addVaultOpen, setAddVaultOpen] = useState(false);
    // Revealed secrets, held only while shown (masking drops them).
    const [revealed, setRevealed] = useState<Record<string, InfraVaultSecret>>({});
    const [newVault, setNewVault] = useState({ name: '', item_type: 'CREDENTIAL', username: '', password: '', note: '', description: '' });
    const [selectedFile, setSelectedFile] = useState<File | null>(null);
    const [editingId, setEditingId] = useState<string | null>(null);
    const [editForm, setEditForm] = useState({ name: '', username: '', password: '', note: '', description: '' });

    const hasAccess = accessCheck?.has_access ?? false;
    const canManage = accessCheck?.can_manage ?? false;
    // Delegating ACL management needs manage_all_infra_vault
    // (backend gate at infra.py:grant_vault_access; GHSA-58q3-f33p-w84m).
    const canDelegateManage = useGlobalPermission('manage_all_infra_vault');
    const [grantAsManager, setGrantAsManager] = useState(false);

    const fetchSecret = async (vi: IVaultItem): Promise<InfraVaultSecret | null> => {
        try {
            return revealed[vi.id] ?? await revealInfraVaultSecret(itemId, vi.id);
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to reveal'));
            return null;
        }
    };

    const toggleReveal = async (vi: IVaultItem) => {
        if (revealed[vi.id]) {
            setRevealed(({ [vi.id]: _, ...rest }) => rest);
            return;
        }
        const secret = await fetchSecret(vi);
        if (secret) setRevealed(prev => ({ ...prev, [vi.id]: secret }));
    };

    const copyToClipboard = async (text: string, label: string) => {
        if (await copyText(text)) toast.success(`${label} copied`);
    };

    const copySecret = async (vi: IVaultItem, field: keyof InfraVaultSecret, label: string) => {
        const value = (await fetchSecret(vi))?.[field];
        if (value) copyToClipboard(value, label);
    };

    const handleAddVault = async () => {
        if (!newVault.name) { toast.error('Name is required'); return; }
        try {
            if (newVault.item_type === 'FILE' && selectedFile) {
                await uploadVaultFile.mutateAsync({
                    infraItemId: itemId,
                    name: newVault.name,
                    description: newVault.description || undefined,
                    file: selectedFile,
                });
            } else {
                await createVault.mutateAsync({
                    infraItemId: itemId,
                    name: newVault.name,
                    item_type: newVault.item_type,
                    username: newVault.username || undefined,
                    password: newVault.password || undefined,
                    note: newVault.note || undefined,
                    description: newVault.description || undefined,
                });
            }
            toast.success('Vault item added');
            setAddVaultOpen(false);
            setNewVault({ name: '', item_type: 'CREDENTIAL', username: '', password: '', note: '', description: '' });
            setSelectedFile(null);
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to add vault item'));
        }
    };

    const handleDeleteVault = async (vi: IVaultItem) => {
        const ok = await confirm({ title: 'Delete Vault Item', description: `Delete "${vi.name}"? This cannot be undone.`, confirmLabel: 'Delete', variant: 'destructive' });
        if (!ok) return;
        try {
            await deleteVault.mutateAsync({ infraItemId: itemId, vaultId: vi.id });
            toast.success('Vault item deleted');
        } catch { toast.error('Failed to delete'); }
    };

    const handleDownload = async (vi: IVaultItem) => {
        try {
            const resp = await api.get(`/infra/items/${itemId}/vault/${vi.id}/download`, { responseType: 'blob' });
            downloadBlob(resp.data, vi.filename || 'file');
        } catch { toast.error('Download failed'); }
    };

    const startEditing = async (vi: IVaultItem) => {
        const secret = (vi.has_password || vi.has_note) ? await fetchSecret(vi) : {};
        if (!secret) return;
        setEditingId(vi.id);
        setEditForm({ name: vi.name, username: vi.username || '', password: secret.password || '', note: secret.note || '', description: vi.description || '' });
    };

    const handleSaveEdit = async () => {
        if (!editingId) return;
        try {
            await updateVault.mutateAsync({
                infraItemId: itemId,
                vaultId: editingId,
                name: editForm.name,
                // The form holds the current secret, so an emptied field
                // means "clear it": null (undefined would keep the old value).
                username: editForm.username || null,
                password: editForm.password || null,
                note: editForm.note || null,
                description: editForm.description || null,
            });
            toast.success('Credential updated');
            setEditingId(null);
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to update'));
        }
    };

    if (!item && isLoading) {
        return (
            <DetailShell onClose={onClose} label="Server details">
                    <DetailHeader><DetailTitle className="sr-only">Loading</DetailTitle></DetailHeader>
                    <div className="flex items-center justify-center py-12">
                        <Spinner size="xl" className="text-primary" />
                    </div>
            </DetailShell>
        );
    }

    if (!item && itemQuery.isError) {
        return (
            <DetailShell onClose={onClose} label="Server details">
                    <DetailHeader><DetailTitle className="sr-only">Couldn&apos;t load item</DetailTitle></DetailHeader>
                    <QueryError title="Couldn't load this item" error={itemQuery.error} onRetry={() => { void itemQuery.refetch(); }} />
            </DetailShell>
        );
    }

    if (!item) return null;

    const typeColor = getTypeColor(item.infra_type);
    const statusConf = getStatusConfig(item.status);
    const allLinked = [...(item.linked_findings || []), ...(item.linked_testcases || []), ...(item.linked_notes || [])];

    const fields = [
        { label: 'IP Address', value: item.ip_address, icon: Wifi },
        { label: 'Internal IP', value: item.internal_ip, icon: Wifi },
        { label: 'Hostname', value: item.hostname, icon: Globe },
        { label: 'Provider', value: item.provider, icon: Globe },
        { label: 'Region', value: item.region, icon: MapPin },
        { label: 'OS', value: item.os, icon: Monitor },
        { label: 'Point of Presence', value: item.point_of_presence, icon: MapPin },
        { label: 'Expires', value: item.expires_on ? `${formatDay(item.expires_on)}${item.auto_renew ? ' (auto-renew)' : ''}` : '', icon: CalendarClock },
        { label: 'Cost', value: costLabel(item, infraSettings?.currency) ?? '', icon: Wallet },
        { label: 'Burned', value: item.burned_on ? `${formatDay(item.burned_on)}${item.burned_reason ? ` — ${item.burned_reason}` : ''}` : '', icon: Flame },
    ].filter(f => f.value);

    // Users not yet granted access (for the grant dropdown)
    const grantableUsers = allUsers.filter(
        (u) => !vaultAccess.some(a => a.user_id === u.id)
    );

    return (
        <DetailShell onClose={onClose} label={`Server ${item.name}`} dialogClassName="sm:max-w-2xl max-h-[85vh] flex flex-col" after={<VaultConfirm />}>
                <DetailHeader>
                    <DetailTitle className="flex items-center gap-2">
                        <Server className="h-5 w-5 text-teal-400" />
                        <span className="truncate" title={item.name}>{item.name}</span>
                    </DetailTitle>
                    <div className="flex items-center gap-2 text-sm text-muted-foreground">
                        <Badge className={cn('text-[10px] px-1.5 py-0.5 leading-none border-none', typeColor)}>
                            {item.infra_type}
                        </Badge>
                        <Badge className={cn('text-[10px] px-1.5 py-0.5 leading-none border-none flex items-center gap-1', statusConf.color)}>
                            <span className={cn('h-1.5 w-1.5 rounded-full', statusConf.dot)} />
                            {statusConf.label}
                        </Badge>
                        <ExpiryCountdown domain={item} />
                        <span className="text-xs"><UsageBadge usage={item.usage} /></span>
                    </div>
                </DetailHeader>

                <div className="flex-1 overflow-y-auto space-y-4 min-h-0">
                    {/* Fields Grid */}
                    {fields.length > 0 && (
                        <div className="grid grid-cols-2 gap-3">
                            {fields.map(f => {
                                const Icon = f.icon;
                                return (
                                    <div key={f.label} className="bg-slate-950/50 rounded-lg border border-slate-800 p-3">
                                        <div className="flex items-center gap-1.5 text-[10px] text-slate-500 uppercase tracking-wider mb-1">
                                            <Icon className="h-3 w-3" />
                                            {f.label}
                                        </div>
                                        <div className="text-sm text-white font-mono">{f.value}</div>
                                    </div>
                                );
                            })}
                        </div>
                    )}

                    {/* Notes */}
                    {item.notes && (
                        <div className="space-y-1">
                            <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest">Notes</h4>
                            <div className="text-sm text-slate-300 whitespace-pre-wrap bg-slate-950/50 rounded-lg border border-slate-800 p-3">
                                {item.notes}
                            </div>
                        </div>
                    )}

                    <Separator className="bg-slate-800/60" />

                    {/* ═══════════ CREDENTIALS VAULT ═══════════ */}
                    <div>
                        <button
                            onClick={() => setVaultOpen(!vaultOpen)}
                            className="flex items-center justify-between w-full text-left group"
                        >
                            <h4 className="text-sm font-semibold text-white flex items-center gap-2">
                                <ShieldCheck className="h-4 w-4 text-amber-400" />
                                Credentials Vault
                                <span className="text-xs text-slate-500">({vaultItems.length})</span>
                            </h4>
                            {vaultOpen ? <ChevronUp className="h-4 w-4 text-slate-500" /> : <ChevronDown className="h-4 w-4 text-slate-500" />}
                        </button>

                        {vaultOpen && (
                            <div className="mt-3 space-y-2">
                                {!hasAccess ? (
                                    <div className="flex items-center gap-3 py-6 justify-center text-slate-500 bg-slate-950/50 rounded-lg border border-slate-800">
                                        <Lock className="h-5 w-5" />
                                        <div className="text-sm">
                                            <p className="font-medium text-slate-400">Access Restricted</p>
                                            <p className="text-xs">Ask an admin to grant you vault access for this item.</p>
                                        </div>
                                    </div>
                                ) : (
                                    <>
                                        {/* Vault Items */}
                                        {vaultLoading ? (
                                            <div className="flex items-center justify-center py-4">
                                                <Spinner size="lg" className="text-primary" />
                                            </div>
                                        ) : vaultQuery.isError ? (
                                            <QueryError compact title="Couldn't load credentials" error={vaultQuery.error} onRetry={() => { void vaultQuery.refetch(); }} />
                                        ) : vaultItems.length === 0 ? (
                                            <p className="text-xs text-slate-500 italic py-3 text-center border border-dashed border-slate-800 rounded-lg">
                                                No credentials stored yet.
                                            </p>
                                        ) : (
                                            <div className="space-y-2">
                                                {vaultItems.map(vi => {
                                                    const conf = VAULT_TYPE_CONFIG[vi.item_type] || VAULT_TYPE_CONFIG.NOTE;
                                                    const VIcon = conf.icon;
                                                    const secret = revealed[vi.id];
                                                    const isRevealed = !!secret;
                                                    return (
                                                        <div key={vi.id} className="bg-slate-950/50 rounded-lg border border-slate-800 p-3 group">
                                                            {editingId === vi.id ? (
                                                                /* ── Edit Mode (type-specific) ── */
                                                                <div className="space-y-2">
                                                                    <div className="flex items-center gap-2">
                                                                        <VIcon className={cn('h-4 w-4 shrink-0', conf.color)} />
                                                                        <span className="text-[10px] text-slate-500">{conf.label}</span>
                                                                    </div>
                                                                    <Input
                                                                        value={editForm.name}
                                                                        onChange={e => setEditForm(f => ({ ...f, name: e.target.value }))}
                                                                        placeholder="Name *"
                                                                        className="h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                                    />

                                                                    {vi.item_type === 'CREDENTIAL' && (
                                                                        <>
                                                                            <Input
                                                                                value={editForm.username}
                                                                                onChange={e => setEditForm(f => ({ ...f, username: e.target.value }))}
                                                                                placeholder="Username"
                                                                                className="h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                                            />
                                                                            <Input
                                                                                value={editForm.password}
                                                                                onChange={e => setEditForm(f => ({ ...f, password: e.target.value }))}
                                                                                placeholder="Password"
                                                                                className="h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                                            />
                                                                            {editForm.password && <PasswordWarning password={editForm.password} />}
                                                                        </>
                                                                    )}

                                                                    {vi.item_type === 'KEY' && (
                                                                        <>
                                                                            <Input
                                                                                value={editForm.username}
                                                                                onChange={e => setEditForm(f => ({ ...f, username: e.target.value }))}
                                                                                placeholder="Username (e.g. root, deploy)"
                                                                                className="h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                                            />
                                                                            <div>
                                                                                <label className="text-[10px] text-slate-500 mb-1 block">Private Key</label>
                                                                                <Textarea
                                                                                    value={editForm.password}
                                                                                    onChange={e => setEditForm(f => ({ ...f, password: e.target.value }))}
                                                                                    placeholder={'-----BEGIN OPENSSH PRIVATE KEY-----\n...\n-----END OPENSSH PRIVATE KEY-----'}
                                                                                    className="min-h-[120px] text-xs font-mono bg-slate-900 border-slate-700 text-green-400 leading-relaxed"
                                                                                />
                                                                            </div>
                                                                            <Input
                                                                                value={editForm.note}
                                                                                onChange={e => setEditForm(f => ({ ...f, note: e.target.value }))}
                                                                                placeholder="Passphrase (optional)"
                                                                                className="h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                                            />
                                                                        </>
                                                                    )}

                                                                    {vi.item_type === 'NOTE' && (
                                                                        <Textarea
                                                                            value={editForm.note}
                                                                            onChange={e => setEditForm(f => ({ ...f, note: e.target.value }))}
                                                                            placeholder="Secure note content"
                                                                            className="min-h-[100px] text-xs bg-slate-900 border-slate-700 text-white"
                                                                        />
                                                                    )}

                                                                    <Input
                                                                        value={editForm.description}
                                                                        onChange={e => setEditForm(f => ({ ...f, description: e.target.value }))}
                                                                        placeholder="Description (optional)"
                                                                        className="h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                                    />
                                                                    <div className="flex gap-2 justify-end">
                                                                        <Button size="sm" variant="outline" className="h-7 text-xs border-slate-700 text-slate-400" onClick={() => setEditingId(null)}>
                                                                            Cancel
                                                                        </Button>
                                                                        <Button
                                                                            size="sm"
                                                                            className="h-7 text-xs bg-primary hover:bg-primary/90 text-white"
                                                                            disabled={updateVault.isPending}
                                                                            onClick={handleSaveEdit}
                                                                        >
                                                                            {updateVault.isPending ? <Spinner size="xs" className="mr-1" /> : <Save className="h-3 w-3 mr-1" />}
                                                                            Save
                                                                        </Button>
                                                                    </div>
                                                                </div>
                                                            ) : (
                                                                /* ── View Mode (type-specific) ── */
                                                                <>
                                                            <div className="flex items-start justify-between gap-2">
                                                                <div className="flex items-center gap-2 min-w-0">
                                                                    <VIcon className={cn('h-4 w-4 shrink-0', conf.color)} />
                                                                    <div className="min-w-0">
                                                                        <span className="text-sm font-bold text-white truncate block">{vi.name}</span>
                                                                        <span className="text-[10px] text-slate-500">{conf.label}</span>
                                                                    </div>
                                                                </div>
                                                                <div className="flex items-center gap-1 shrink-0 opacity-0 group-hover:opacity-100 transition-opacity">
                                                                    {vi.item_type === 'FILE' && (
                                                                        <button aria-label="Download" onClick={() => handleDownload(vi)} className="p-1 text-slate-500 hover:text-cyan-400 transition-colors" title="Download">
                                                                            <Download className="h-3.5 w-3.5" />
                                                                        </button>
                                                                    )}
                                                                    {canManage && vi.item_type !== 'FILE' && (
                                                                        <button aria-label="Edit" onClick={() => startEditing(vi)} className="p-1 text-slate-600 hover:text-amber-400 transition-colors" title="Edit">
                                                                            <Pencil className="h-3.5 w-3.5" />
                                                                        </button>
                                                                    )}
                                                                    {canManage && (
                                                                        <button aria-label="Delete" onClick={() => handleDeleteVault(vi)} className="p-1 text-slate-600 hover:text-red-400 transition-colors" title="Delete">
                                                                            <Trash2 className="h-3.5 w-3.5" />
                                                                        </button>
                                                                    )}
                                                                </div>
                                                            </div>

                                                            {/* ─ CREDENTIAL view ─ */}
                                                            {vi.item_type === 'CREDENTIAL' && (
                                                                <>
                                                                    {vi.username && (
                                                                        <div className="mt-2 flex items-center gap-2 text-xs">
                                                                            <span className="text-slate-500 w-16 shrink-0">User</span>
                                                                            <code className="text-slate-300 font-mono bg-slate-900 px-2 py-0.5 rounded flex-1 truncate">{vi.username}</code>
                                                                            <button aria-label="Copy username" onClick={() => copyToClipboard(vi.username!, 'Username')} className="p-1 text-slate-600 hover:text-white">
                                                                                <Copy className="h-3 w-3" />
                                                                            </button>
                                                                        </div>
                                                                    )}
                                                                    {vi.has_password && (
                                                                        <div className="mt-1 flex items-center gap-2 text-xs">
                                                                            <span className="text-slate-500 w-16 shrink-0">Pass</span>
                                                                            <code className="text-slate-300 font-mono bg-slate-900 px-2 py-0.5 rounded flex-1 truncate">
                                                                                {isRevealed ? secret.password : '••••••••••••'}
                                                                            </code>
                                                                            <button aria-label={isRevealed ? 'Hide password' : 'Show password'} onClick={() => toggleReveal(vi)} className="p-1 text-slate-600 hover:text-white">
                                                                                {isRevealed ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
                                                                            </button>
                                                                            <button aria-label="Copy password" onClick={() => copySecret(vi, 'password', 'Password')} className="p-1 text-slate-600 hover:text-white">
                                                                                <Copy className="h-3 w-3" />
                                                                            </button>
                                                                        </div>
                                                                    )}
                                                                </>
                                                            )}

                                                            {/* ─ KEY view ─ */}
                                                            {vi.item_type === 'KEY' && (
                                                                <>
                                                                    {vi.username && (
                                                                        <div className="mt-2 flex items-center gap-2 text-xs">
                                                                            <span className="text-slate-500 w-16 shrink-0">User</span>
                                                                            <code className="text-slate-300 font-mono bg-slate-900 px-2 py-0.5 rounded flex-1 truncate">{vi.username}</code>
                                                                            <button aria-label="Copy username" onClick={() => copyToClipboard(vi.username!, 'Username')} className="p-1 text-slate-600 hover:text-white">
                                                                                <Copy className="h-3 w-3" />
                                                                            </button>
                                                                        </div>
                                                                    )}
                                                                    {vi.has_password && (
                                                                        <div className="mt-2">
                                                                            <div className="flex items-center justify-between mb-1">
                                                                                <span className="text-[10px] text-slate-500">Private Key</span>
                                                                                <div className="flex items-center gap-1">
                                                                                    <button aria-label={isRevealed ? 'Hide private key' : 'Show private key'} onClick={() => toggleReveal(vi)} className="p-1 text-slate-600 hover:text-white" title={isRevealed ? 'Hide' : 'Show'}>
                                                                                        {isRevealed ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
                                                                                    </button>
                                                                                    <button aria-label="Copy" onClick={() => copySecret(vi, 'password', 'Key')} className="p-1 text-slate-600 hover:text-white" title="Copy">
                                                                                        <Copy className="h-3 w-3" />
                                                                                    </button>
                                                                                </div>
                                                                            </div>
                                                                            {isRevealed ? (
                                                                                <pre className="text-[10px] font-mono text-green-400 bg-slate-900 border border-slate-800 rounded-lg p-2 overflow-x-auto max-h-[200px] overflow-y-auto whitespace-pre leading-relaxed">
                                                                                    {secret.password}
                                                                                </pre>
                                                                            ) : (
                                                                                <div className="text-xs text-slate-500 bg-slate-900 border border-slate-800 rounded-lg p-2 font-mono">
                                                                                    ••••••••••••
                                                                                </div>
                                                                            )}
                                                                        </div>
                                                                    )}
                                                                    {vi.has_note && (
                                                                        <div className="mt-1 flex items-center gap-2 text-xs">
                                                                            <span className="text-slate-500 w-16 shrink-0">Phrase</span>
                                                                            <code className="text-slate-300 font-mono bg-slate-900 px-2 py-0.5 rounded flex-1 truncate">
                                                                                {isRevealed ? secret.note : '••••••••'}
                                                                            </code>
                                                                            <button aria-label="Copy passphrase" onClick={() => copySecret(vi, 'note', 'Passphrase')} className="p-1 text-slate-600 hover:text-white">
                                                                                <Copy className="h-3 w-3" />
                                                                            </button>
                                                                        </div>
                                                                    )}
                                                                </>
                                                            )}

                                                            {/* ─ NOTE view ─ */}
                                                            {vi.item_type === 'NOTE' && vi.has_note && (
                                                                isRevealed ? (
                                                                    <div className="mt-2 flex items-start gap-2">
                                                                        <div className="flex-1 text-xs text-slate-300 whitespace-pre-wrap bg-slate-900/50 p-2 rounded border border-slate-800">{secret.note}</div>
                                                                        <button aria-label="Hide" onClick={() => toggleReveal(vi)} className="p-1 text-slate-600 hover:text-white" title="Hide">
                                                                            <EyeOff className="h-3 w-3" />
                                                                        </button>
                                                                    </div>
                                                                ) : (
                                                                    <button onClick={() => toggleReveal(vi)} className="mt-2 flex items-center gap-1.5 text-xs text-slate-500 hover:text-white">
                                                                        <Eye className="h-3 w-3" /> Show note
                                                                    </button>
                                                                )
                                                            )}

                                                            {/* ─ FILE view ─ */}
                                                            {vi.item_type === 'FILE' && vi.filename && (
                                                                <div className="mt-2 flex items-center gap-2 text-xs text-slate-400">
                                                                    <FileText className="h-3 w-3" />
                                                                    <span className="font-mono truncate">{vi.filename}</span>
                                                                </div>
                                                            )}

                                                            {vi.description && (
                                                                <p className="mt-1.5 text-[10px] text-slate-500 italic">{vi.description}</p>
                                                            )}
                                                                </>
                                                            )}
                                                        </div>
                                                    );
                                                })}
                                            </div>
                                        )}

                                        {/* Add vault item form */}
                                        {canManage && (
                                            <>
                                                {addVaultOpen ? (
                                                    <div className="bg-slate-950/50 rounded-lg border border-amber-500/20 p-3 space-y-2">
                                                        <div className="flex gap-2">
                                                            <Input
                                                                value={newVault.name}
                                                                onChange={e => setNewVault(v => ({ ...v, name: e.target.value }))}
                                                                placeholder="Name *"
                                                                className="flex-1 h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                            />
                                                            <Select value={newVault.item_type} onValueChange={v => setNewVault(nv => ({ ...nv, item_type: v }))}>
                                                                <SelectTrigger className="w-32 h-8 text-xs bg-slate-900 border-slate-700 text-white">
                                                                    <SelectValue />
                                                                </SelectTrigger>
                                                                <SelectContent>
                                                                    <SelectItem value="CREDENTIAL">Credential</SelectItem>
                                                                    <SelectItem value="KEY">SSH Key / Secret</SelectItem>
                                                                    <SelectItem value="NOTE">Secure Note</SelectItem>
                                                                    <SelectItem value="FILE">File</SelectItem>
                                                                </SelectContent>
                                                            </Select>
                                                        </div>
                                                        {/* ─ Type-specific add fields ─ */}
                                                        {newVault.item_type === 'CREDENTIAL' && (
                                                            <>
                                                                <Input
                                                                    value={newVault.username}
                                                                    onChange={e => setNewVault(v => ({ ...v, username: e.target.value }))}
                                                                    placeholder="Username"
                                                                    className="h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                                />
                                                                <Input
                                                                    type="password"
                                                                    value={newVault.password}
                                                                    onChange={e => setNewVault(v => ({ ...v, password: e.target.value }))}
                                                                    placeholder="Password"
                                                                    className="h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                                />
                                                                {newVault.password && <PasswordWarning password={newVault.password} />}
                                                                <Textarea
                                                                    value={newVault.note}
                                                                    onChange={e => setNewVault(v => ({ ...v, note: e.target.value }))}
                                                                    placeholder="Notes (optional)"
                                                                    className="min-h-[50px] text-xs bg-slate-900 border-slate-700 text-white"
                                                                />
                                                            </>
                                                        )}

                                                        {newVault.item_type === 'KEY' && (
                                                            <>
                                                                <Input
                                                                    value={newVault.username}
                                                                    onChange={e => setNewVault(v => ({ ...v, username: e.target.value }))}
                                                                    placeholder="Username (e.g. root, deploy)"
                                                                    className="h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                                />
                                                                <div>
                                                                    <label className="text-[10px] text-slate-500 mb-1 block">Private Key</label>
                                                                    <Textarea
                                                                        value={newVault.password}
                                                                        onChange={e => setNewVault(v => ({ ...v, password: e.target.value }))}
                                                                        placeholder={'-----BEGIN OPENSSH PRIVATE KEY-----\n...\n-----END OPENSSH PRIVATE KEY-----'}
                                                                        className="min-h-[120px] text-xs font-mono bg-slate-900 border-slate-700 text-green-400 leading-relaxed"
                                                                    />
                                                                </div>
                                                                <Input
                                                                    value={newVault.note}
                                                                    onChange={e => setNewVault(v => ({ ...v, note: e.target.value }))}
                                                                    placeholder="Passphrase (optional)"
                                                                    className="h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                                />
                                                            </>
                                                        )}

                                                        {newVault.item_type === 'NOTE' && (
                                                            <Textarea
                                                                value={newVault.note}
                                                                onChange={e => setNewVault(v => ({ ...v, note: e.target.value }))}
                                                                placeholder="Secure note content"
                                                                className="min-h-[100px] text-xs bg-slate-900 border-slate-700 text-white"
                                                            />
                                                        )}
                                                        {newVault.item_type === 'FILE' && (
                                                            !selectedFile ? (
                                                                <FileDropzone
                                                                    onFiles={files => setSelectedFile(files[0])}
                                                                    maxSizeBytes={uploadLimits.vault_file}
                                                                    compact
                                                                    hint="Keys, certs, or configs"
                                                                />
                                                            ) : (
                                                                <SelectedFileCard
                                                                    file={selectedFile}
                                                                    onRemove={() => setSelectedFile(null)}
                                                                />
                                                            )
                                                        )}
                                                        <Input
                                                            value={newVault.description}
                                                            onChange={e => setNewVault(v => ({ ...v, description: e.target.value }))}
                                                            placeholder="Description (optional)"
                                                            className="h-8 text-xs bg-slate-900 border-slate-700 text-white"
                                                        />
                                                        <div className="flex gap-2 justify-end">
                                                            <Button size="sm" variant="outline" className="h-7 text-xs border-slate-700 text-slate-400" onClick={() => { setAddVaultOpen(false); setSelectedFile(null); }}>
                                                                Cancel
                                                            </Button>
                                                            <Button
                                                                size="sm"
                                                                className="h-7 text-xs bg-primary hover:bg-primary/90 text-white"
                                                                disabled={createVault.isPending || uploadVaultFile.isPending}
                                                                onClick={handleAddVault}
                                                            >
                                                                {(createVault.isPending || uploadVaultFile.isPending) ? <Spinner size="xs" className="mr-1" /> : <Plus className="h-3 w-3 mr-1" />}
                                                                Add
                                                            </Button>
                                                        </div>
                                                    </div>
                                                ) : (
                                                    <div className="flex items-center gap-2">
                                                        <button
                                                            onClick={() => setAddVaultOpen(true)}
                                                            className="text-[10px] text-amber-400 hover:text-amber-300 transition-colors flex items-center gap-0.5"
                                                        >
                                                            <Plus className="h-3 w-3" /> Add Credential
                                                        </button>
                                                        <button
                                                            onClick={() => setAccessOpen(!accessOpen)}
                                                            className="text-[10px] text-slate-500 hover:text-slate-300 transition-colors flex items-center gap-0.5 ml-auto"
                                                        >
                                                            <UserPlus className="h-3 w-3" /> Manage Access
                                                        </button>
                                                    </div>
                                                )}
                                            </>
                                        )}

                                        {/* Access management */}
                                        {accessOpen && canManage && (
                                            <div className="bg-slate-950/50 rounded-lg border border-slate-800 p-3 space-y-2">
                                                <h5 className="text-[10px] font-black text-slate-500 uppercase tracking-widest">Vault Access</h5>
                                                {vaultAccess.length === 0 ? (
                                                    <p className="text-xs text-slate-500 italic">Only admins/team leads have access.</p>
                                                ) : (
                                                    <div className="space-y-1">
                                                        {vaultAccess.map(a => (
                                                            <div key={a.user_id} className="flex items-center justify-between text-xs bg-slate-900/50 rounded p-2">
                                                                <span className="text-slate-300 flex items-center gap-1.5">
                                                                    {a.display_name || a.username}
                                                                    {a.can_manage && (
                                                                        <Badge className="text-[9px] py-0.5 leading-none px-1 bg-amber-500/15 text-amber-400 border-amber-500/30">
                                                                            Manager
                                                                        </Badge>
                                                                    )}
                                                                </span>
                                                                <button aria-label="Revoke access"
                                                                    onClick={async () => {
                                                                        if (!await confirm({ title: 'Revoke Access', description: `Revoke ${a.display_name || a.username}'s access to this item's vault?`, confirmLabel: 'Revoke' })) return;
                                                                        try {
                                                                            await revokeAccess.mutateAsync({ infraItemId: itemId, userId: a.user_id });
                                                                            toast.success('Access revoked');
                                                                        } catch (err) {
                                                                            toast.error(apiErrorMessage(err, 'Failed to revoke access'));
                                                                        }
                                                                    }}
                                                                    className="text-slate-600 hover:text-red-400 transition-colors"
                                                                >
                                                                    <X className="h-3 w-3" />
                                                                </button>
                                                            </div>
                                                        ))}
                                                    </div>
                                                )}
                                                {grantableUsers.length > 0 && (
                                                    <div className="space-y-1.5">
                                                        {canDelegateManage && (
                                                            <label className="flex items-center gap-1.5 text-[10px] text-slate-400 cursor-pointer">
                                                                <input
                                                                    type="checkbox"
                                                                    checked={grantAsManager}
                                                                    onChange={(e) => setGrantAsManager(e.target.checked)}
                                                                    className="h-3 w-3 rounded bg-slate-900 border-slate-700"
                                                                />
                                                                Grant as manager (can also grant/revoke view-only access on this item)
                                                            </label>
                                                        )}
                                                        <Select onValueChange={async (userId) => {
                                                            try {
                                                                await grantAccess.mutateAsync({ infraItemId: itemId, userId, canManage: grantAsManager });
                                                                toast.success(grantAsManager ? 'Granted with manage' : 'Access granted');
                                                                setGrantAsManager(false);
                                                            } catch (err) {
                                                                toast.error(apiErrorMessage(err, 'Failed to grant access'));
                                                            }
                                                        }}>
                                                            <SelectTrigger className="h-8 text-xs bg-slate-900 border-slate-700 text-white">
                                                                <SelectValue placeholder="Grant access to…" />
                                                            </SelectTrigger>
                                                            <SelectContent>
                                                                {grantableUsers.map((u) => (
                                                                    <SelectItem key={u.id} value={u.id}>
                                                                        {/* /users has no display_name (it was always undefined here) */}
                                                                        {u.username} <span className="text-slate-500 ml-1">@{u.username}</span>
                                                                    </SelectItem>
                                                                ))}
                                                            </SelectContent>
                                                        </Select>
                                                    </div>
                                                )}
                                            </div>
                                        )}
                                    </>
                                )}
                            </div>
                        )}
                    </div>

                    <Separator className="bg-slate-800/60" />

                    {/* Domains that point at this server */}
                    <ServerDomainsSection domains={item.domains ?? []} onNavigate={onClose} />

                    <Separator className="bg-slate-800/60" />

                    <InfraUsageHistory target={{ kind: 'server', id: item.id }} targetName={item.name} />

                    <Separator className="bg-slate-800/60" />

                    {/* Linked Entities */}
                    <CollapsibleSection icon={Link2} iconColor="text-primary" title="Linked entities" count={allLinked.length} defaultOpen={false}>
                        <LinkedEntitiesList
                            entities={allLinked}
                            emptyText="No linked findings, test cases, or notes yet."
                            onUnlink={async (entity) => {
                                await unlinkInfra.mutateAsync({ itemId, entityType: entity.type, entityId: entity.id });
                                toast.success('Unlinked');
                            }}
                        />
                    </CollapsibleSection>

                    {/* Meta */}
                    <div className="flex items-center gap-4 text-xs text-slate-500 border-t border-slate-800 pt-3">
                        <span>Created {timeAgo(item.created_at)}</span>
                        <span>Updated {timeAgo(item.updated_at)}</span>
                    </div>
                </div>
        </DetailShell>
    );
}

// ── Main Page ───────────────────────────────────────────────────

const emptyForm = {
    name: '', infra_type: 'OTHER', status: 'ACTIVE',
    ip_address: '', internal_ip: '', hostname: '', provider: '',
    region: '', os: '', point_of_presence: '', notes: '',
    expires_on: '', auto_renew: false, burned_on: '', burned_reason: '',
    cost_amount: '', cost_period: 'MONTHLY' as CostPeriod,
};

/** The list's view state in the URL (search, filters, sort, view, page). */
const SPEC = {
    tab: { kind: 'enum', values: ['servers', 'domains'], default: 'servers' },
    q: { kind: 'string' },
    dstatus: { kind: 'array', values: ['AVAILABLE', 'IN_USE', 'BURNED', 'EXPIRED', 'RETIRED'] },
    expiring: { kind: 'string' },
    usage: { kind: 'string', pattern: /^(in_use|idle)$/ },
    sort: { kind: 'string' },
    view: { kind: 'enum', values: ['cards', 'table'], default: 'cards' },
    type: { kind: 'string' },
    status: { kind: 'array', values: ['ACTIVE', 'STANDBY', 'BURNED', 'EXPIRED', 'DECOMMISSIONED'] },
    page: { kind: 'int', default: 1, min: 1 },
    size: { kind: 'int', default: 50, min: 1, max: 500 },
} satisfies ParamSpec;

// useSearchParams (the list's URL state) needs a Suspense boundary for the
// production build's prerender.
export default function InfrastructurePage() {
    return <Suspense fallback={null}><Infrastructure /></Suspense>;
}

function Infrastructure() {
    const [p, setP] = useListParams(SPEC);
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.infraServers.max, page: p.page, size: p.size, setPage: (n) => setP({ page: n }), setSize: (n) => setP({ size: n }), resetKey: p });
    const [search, setSearch] = useState(p.q);
    const debouncedSearch = useDebounce(search, 300);
    useEffect(() => { if (debouncedSearch !== p.q) setP({ q: debouncedSearch }); }, [debouncedSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearch(p.q); }, [p.q]);
    const typeFilter = p.type;
    const statusFilter = p.status;

    // Live updates: infra is a shared global resource — refresh when any user
    // creates/edits/deletes an item (broadcast to dashboard/global).
    useLiveInvalidate({ events: ['infra_updated'], keys: [['infra-items'], ['infra-domains'], ['infra-assignments'], ['infra-summary']] });

    const { data: infraTypes = [] } = useConfigurableTypes('infra');

    const onServers = p.tab === 'servers';
    const sorting = sortParams(p.sort);
    const expiring = p.expiring === '1';
    const itemsQuery = useInfraItems({
        q: p.q || undefined,
        infra_type: typeFilter || undefined,
        status: statusFilter.length ? statusFilter : undefined,
        usage: (p.usage || undefined) as 'in_use' | 'idle' | undefined,
        expiring_within: expiring ? 30 : undefined,
        ...(sorting.sort_by ? sorting : expiring ? { sort_by: 'expires_on' } : {}),
        ...paging.request,
    }, onServers);
    const { data, isLoading, isFetching } = itemsQuery;
    const items = data?.items || [];
    const totalItems = data?.total || 0;
    // Skeleton rows: what this list (in this view) showed last time.
    const tableBodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows(`infra_servers_${p.view}`, {
        cap: paging.request.limit, fallback: 6,
        rendered: !onServers || isLoading || itemsQuery.isError ? undefined : items.length, total: data?.total,
        bodyRef: p.view === 'table' ? tableBodyRef : undefined,
    });
    const { data: infraSettings } = useInfraSettings();
    const currency = infraSettings?.currency;

    // Bulk selection: a new filter or page starts a new one.
    const [selected, setSelected] = useState<Set<string>>(new Set());
    const filterKey = JSON.stringify([p.tab, p.q, p.type, p.status, p.usage, p.expiring, p.sort, p.page, p.size]);
    useEffect(() => { setSelected(new Set()); }, [filterKey]);
    const toggleSelected = (id: string, on: boolean) => setSelected(prev => {
        const next = new Set(prev);
        if (on) next.add(id); else next.delete(id);
        return next;
    });

    // The summary strip's numbers are filters: each opens its tab with only that filter.
    const stripCurrent: StripFilter = {
        tab: p.tab as 'servers' | 'domains',
        usage: (p.usage || undefined) as StripFilter['usage'],
        expiring,
        burned: (onServers ? p.status : p.dstatus).join() === 'BURNED',
    };
    const applyStrip = (f: StripFilter) => {
        setSearch('');
        setP({
            tab: f.tab, q: '', type: '', page: 1,
            usage: f.usage ?? '',
            expiring: f.expiring ? '1' : '',
            status: f.tab === 'servers' && f.burned ? ['BURNED'] : [],
            dstatus: f.tab === 'domains' && f.burned ? ['BURNED'] : [],
        });
    };

    const createItem = useCreateInfraItem();
    const updateItem = useUpdateInfraItem();
    const deleteItem = useDeleteInfraItem();

    const canCreate = useGlobalPermission('infra_create');
    const canEdit = useGlobalPermission('infra_edit');
    const canDelete = useGlobalPermission('infra_delete');
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const [createOpen, setCreateOpen] = useState(false);
    const [editingId, setEditingId] = useState<string | null>(null);
    const [detailItem, setDetailItem] = useState<string | null>(null);
    const [form, setForm] = useState(emptyForm);

    // Used for create and edit: an emptied optional field is null, which
    // clears it on edit (undefined would leave the old value).
    const payloadFrom = (f: typeof emptyForm) => ({
        ...f,
        expires_on: f.expires_on || null,
        burned_on: f.burned_on || null,
        burned_reason: f.burned_reason.trim() || null,
        cost_amount: costAmountValue(f.cost_amount),
        cost_period: costAmountValue(f.cost_amount) == null ? null : f.cost_period,
        ip_address: f.ip_address || null,
        internal_ip: f.internal_ip || null,
        hostname: f.hostname || null,
        provider: f.provider || null,
        region: f.region || null,
        os: f.os || null,
        point_of_presence: f.point_of_presence || null,
        notes: f.notes || null,
    });

    const openCreate = () => { setEditingId(null); setForm(emptyForm); setCreateOpen(true); };
    const openEdit = (item: InfraItem) => {
        setEditingId(item.id);
        setForm({
            name: item.name,
            infra_type: item.infra_type,
            status: item.status,
            ip_address: item.ip_address || '',
            internal_ip: item.internal_ip || '',
            hostname: item.hostname || '',
            provider: item.provider || '',
            region: item.region || '',
            os: item.os || '',
            point_of_presence: item.point_of_presence || '',
            notes: item.notes || '',
            expires_on: item.expires_on || '',
            auto_renew: !!item.auto_renew,
            burned_on: item.burned_on || '',
            burned_reason: item.burned_reason || '',
            cost_amount: item.cost_amount != null ? String(item.cost_amount) : '',
            cost_period: item.cost_period ?? 'MONTHLY',
        });
        setCreateOpen(true);
    };
    const closeDialog = () => { setCreateOpen(false); setEditingId(null); setForm(emptyForm); };

    const removeItem = async (item: InfraItem) => {
        const ok = await confirm({
            title: 'Delete Infrastructure Item',
            description: `Are you sure you want to delete "${item.name}"? Its stored credentials and files and its assignment history are deleted with it; linked engagements, assets and domains are only unlinked.`,
            confirmLabel: 'Delete',
            variant: 'destructive',
        });
        if (!ok) return;
        try {
            await deleteItem.mutateAsync(item.id);
            // The detail pane mustn't keep showing what's gone.
            setDetailItem(cur => (cur === item.id ? null : cur));
            toast.success('Infrastructure item deleted');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to delete'));
        }
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        try {
            if (editingId) {
                await updateItem.mutateAsync({ id: editingId, ...payloadFrom(form) });
                toast.success('Infrastructure item updated');
            } else {
                await createItem.mutateAsync(payloadFrom(form));
                toast.success('Infrastructure item created');
            }
            closeDialog();
        } catch (err) {
            toast.error(apiErrorMessage(err, editingId ? 'Failed to update' : 'Failed to create'));
        }
    };

    return (
        <DashboardLayout>
            <PageShell>
                {/* Page Header */}
                <PageHeader icon={Server} title="Infrastructure" actions={<>
                    {canCreate && onServers && (
                        <Button onClick={openCreate} className="bg-primary hover:bg-primary/90 text-white gap-2">
                            <Plus className="h-4 w-4" />
                            Add Infrastructure
                        </Button>
                    )}
                </>} />
                <PageReminder slot="page.infrastructure" />

                <InfraSummaryStrip current={stripCurrent} onFilter={applyStrip} />

                <Tabs value={p.tab} onValueChange={v => setP({ tab: v, page: 1 })} className="space-y-4">
                <SubTabsList>
                    <SubTabsTrigger value="servers" icon={Server}>Servers</SubTabsTrigger>
                    <SubTabsTrigger value="domains" icon={Globe}>Domains</SubTabsTrigger>
                </SubTabsList>

                <TabsContent value="domains" className="mt-0">
                    {!onServers && (
                        <DomainsTab
                            q={p.q} search={search} onSearch={setSearch}
                            status={p.dstatus} onStatus={v => setP({ dstatus: v, page: 1 })}
                            expiring={expiring} onExpiring={v => setP({ expiring: v ? '1' : '', page: 1 })}
                            usage={p.usage} onUsage={v => setP({ usage: v, page: 1 })}
                            sort={p.sort} onSort={v => setP({ sort: v, page: 1 })}
                            view={p.view} onView={v => setP({ view: v })}
                            page={p.page} size={p.size} onPage={n => setP({ page: n })} onSize={n => setP({ size: n })}
                        />
                    )}
                </TabsContent>

                <TabsContent value="servers" className="mt-0 space-y-4">
                {/* Filters */}
                <div className="flex items-center gap-3 flex-wrap">
                    <div className="relative flex-1 min-w-[12rem] max-w-sm">
                        <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                        <Input
                            value={search}
                            onChange={e => setSearch(e.target.value)}
                            placeholder="Search name, IP, hostname…"
                            className="pl-9 bg-slate-900/50 border-slate-800 text-white"
                        />
                    </div>
                    <Select value={typeFilter} onValueChange={v => setP({ type: v === 'ALL' ? '' : v, page: 1 })}>
                        <SelectTrigger className="w-40 bg-slate-900/50 border-slate-800 text-white">
                            <SelectValue placeholder="All Types" />
                        </SelectTrigger>
                        <SelectContent>
                            <SelectItem value="ALL">All Types</SelectItem>
                            {infraTypes.map(t => (
                                <SelectItem key={t.name} value={t.name}>{t.name}</SelectItem>
                            ))}
                        </SelectContent>
                    </Select>
                    <MultiSelectFilter
                        label="All statuses" countNoun="status" countNounPlural="statuses" searchable={false}
                        options={STATUS_OPTIONS.map(s => ({ value: s.value, label: s.label, badgeClass: s.color }))}
                        selected={statusFilter} onChange={v => setP({ status: v, page: 1 })}
                    />
                    <UsageSelect value={p.usage} onChange={v => setP({ usage: v, page: 1 })} />
                    <label className="flex items-center gap-2 text-xs text-slate-400 cursor-pointer">
                        <Switch checked={expiring} onCheckedChange={v => setP({ expiring: v ? '1' : '', page: 1 })} aria-label="Expiring soon" />
                        Expiring within 30 days
                    </label>
                    <SortSelect value={p.sort} onChange={v => setP({ sort: v, page: 1 })} />
                    <ViewToggle value={p.view} onChange={v => setP({ view: v })} />
                    <div className="text-xs text-slate-500 ml-auto">
                        {totalItems} {pluralize(totalItems, 'item')}
                    </div>
                </div>

                {canEdit && (
                    <InfraBulkBar kind="server" selected={[...selected]} statuses={BULK_STATUSES}
                        onClear={() => setSelected(new Set())} />
                )}

                <SplitView detail={detailItem && <InfraDetailDialog key={detailItem} itemId={detailItem} onClose={() => setDetailItem(null)} />}>
                {/* Items Grid */}
                <LoadSwap loading={isLoading}>
                {isLoading ? (
                    <InfraListSkeleton view={p.view} rows={expected.rows} rowHeight={expected.rowHeight} label="Loading infrastructure" />
                ) : itemsQuery.isError ? (
                    <QueryError title="Couldn't load infrastructure" error={itemsQuery.error} onRetry={() => { void itemsQuery.refetch(); }} />
                ) : items.length === 0 ? (
                    <Card className="border-slate-800 bg-slate-900/30">
                        <CardContent className="flex flex-col items-center justify-center py-16 text-center">
                            <Server className="h-12 w-12 text-slate-700 mb-3" />
                            <p className="text-slate-400 font-medium">{p.q || typeFilter || statusFilter.length || p.usage || expiring ? 'No servers match' : 'No infrastructure items yet'}</p>
                            <p className="text-sm text-slate-600 mt-1">Add your red team assets and C2 infrastructure to track them.</p>
                        </CardContent>
                    </Card>
                ) : p.view === 'table' ? (
                    <div className="rounded-lg border border-slate-800 bg-slate-900/50 overflow-x-auto">
                        <Table>
                            <TableHeader>
                                <TableRow className="border-slate-800 hover:bg-transparent">
                                    {canEdit && (
                                        <TableHead className="w-8">
                                            <SelectAllCheckbox ids={items.map(i => i.id)} selected={selected} onChange={setSelected} />
                                        </TableHead>
                                    )}
                                    <TableHead>Name</TableHead>
                                    <TableHead>Type</TableHead>
                                    <TableHead>Status</TableHead>
                                    <TableHead>Used by</TableHead>
                                    <TableHead>IP</TableHead>
                                    <TableHead>Provider</TableHead>
                                    <TableHead>Expires</TableHead>
                                    <TableHead className="text-right">Cost</TableHead>
                                    <TableHead className="w-16" />
                                </TableRow>
                            </TableHeader>
                            <TableBody ref={tableBodyRef}>
                                {items.map(item => {
                                    const st = getStatusConfig(item.status);
                                    return (
                                        <TableRow key={item.id} className={cn('border-slate-800 cursor-pointer text-xs', detailItem === item.id && 'bg-primary/10 hover:bg-primary/10')}
                                            aria-current={detailItem === item.id || undefined} {...activate(() => setDetailItem(item.id))}>
                                            {canEdit && (
                                                <TableCell onClick={e => e.stopPropagation()} onKeyDown={e => e.stopPropagation()}>
                                                    <Checkbox aria-label={`Select ${item.name}`} checked={selected.has(item.id)}
                                                        onCheckedChange={c => toggleSelected(item.id, !!c)} />
                                                </TableCell>
                                            )}
                                            <TableCell className="font-medium text-white max-w-[14rem] truncate" title={item.name}>{item.name}</TableCell>
                                            <TableCell>
                                                <Badge className={cn('text-[10px] px-1.5 py-0.5 leading-none border-none', getTypeColor(item.infra_type))}>{item.infra_type}</Badge>
                                            </TableCell>
                                            <TableCell>
                                                <Badge className={cn('text-[10px] px-1.5 py-0.5 leading-none border-none flex items-center gap-1 w-fit', st.color)}>
                                                    <span className={cn('h-1.5 w-1.5 rounded-full', st.dot)} />{st.label}
                                                </Badge>
                                            </TableCell>
                                            <TableCell className="max-w-[18rem]"><UsageBadge usage={item.usage} compact /></TableCell>
                                            <TableCell className="font-mono text-slate-400">{item.ip_address || '—'}</TableCell>
                                            <TableCell className="text-slate-400">{item.provider || '—'}</TableCell>
                                            <TableCell>
                                                <div className="flex items-center gap-2">
                                                    <span className="text-slate-400 whitespace-nowrap">{formatDay(item.expires_on) || '—'}</span>
                                                    <ExpiryCountdown domain={item} />
                                                </div>
                                            </TableCell>
                                            <TableCell className="text-right whitespace-nowrap"><CostBadge item={item} currency={currency} /></TableCell>
                                            <TableCell>
                                                <div className="flex items-center justify-end gap-0.5">
                                                    {canEdit && (
                                                        <Button aria-label="Edit" title="Edit" variant="ghost" size="icon" className="h-6 w-6 text-slate-500 hover:text-white"
                                                            onClick={e => { e.stopPropagation(); openEdit(item); }}>
                                                            <Pencil className="h-3 w-3" />
                                                        </Button>
                                                    )}
                                                    {canDelete && (
                                                        <Button aria-label="Delete" title="Delete" variant="ghost" size="icon" className="h-6 w-6 text-slate-500 hover:text-red-400"
                                                            onClick={e => { e.stopPropagation(); void removeItem(item); }}>
                                                            <Trash2 className="h-3 w-3" />
                                                        </Button>
                                                    )}
                                                </div>
                                            </TableCell>
                                        </TableRow>
                                    );
                                })}
                            </TableBody>
                        </Table>
                    </div>
                ) : (
                    <div className="grid gap-3">
                        {items.map(item => (
                            <InfraCard
                                key={item.id}
                                item={item}
                                currency={currency}
                                selected={selected.has(item.id)}
                                onSelect={canEdit ? on => toggleSelected(item.id, on) : undefined}
                                onView={() => setDetailItem(item.id)}
                                active={detailItem === item.id}
                                onEdit={() => openEdit(item)}
                                canEdit={canEdit}
                                onDelete={() => removeItem(item)}
                                canDelete={canDelete}
                            />
                        ))}
                        {/* end infra cards */}
                    </div>
                )}

                {isLoading
                    ? <ListPagination {...paging.pager} total={expected.total ?? 0} placeholder />
                    : <ListPagination {...paging.pager} total={totalItems} isFetching={isFetching} />}
                </LoadSwap>
                </SplitView>
                </TabsContent>
                </Tabs>
            </PageShell>

            {/* ── Create Dialog ─────────────────────────────────── */}
            <Dialog open={createOpen} onOpenChange={(o) => { if (!o) closeDialog(); }}>
                <DialogContent className="bg-slate-900 border-slate-700 text-white sm:max-w-lg max-h-[85vh] overflow-y-auto">
                    <DialogHeader>
                        <DialogTitle className="flex items-center gap-2">
                            <Server className="h-5 w-5 text-primary" />
                            {editingId ? 'Edit Infrastructure' : 'Add Infrastructure'}
                        </DialogTitle>
                        <DialogDescription>{editingId ? 'Update this red team asset' : 'Register a new red team asset'}</DialogDescription>
                    </DialogHeader>
                    <form onSubmit={handleSubmit} className="space-y-4">
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Name *</Label>
                            <Input
                                value={form.name}
                                onChange={e => setForm({ ...form, name: e.target.value })}
                                required
                                className="bg-slate-800/50 border-slate-700 text-white"
                                placeholder="e.g. East Coast C2, AWS Redirector 1"
                            />
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Type</Label>
                                <Select value={form.infra_type} onValueChange={v => setForm({ ...form, infra_type: v })}>
                                    <SelectTrigger className="bg-slate-800/50 border-slate-700 text-white">
                                        <SelectValue />
                                    </SelectTrigger>
                                    <SelectContent>
                                        {infraTypes.map(t => (
                                            <SelectItem key={t.name} value={t.name}>{t.name}</SelectItem>
                                        ))}
                                    </SelectContent>
                                </Select>
                            </div>
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Status</Label>
                                <Select value={form.status} onValueChange={v => setForm({ ...form, status: v })}>
                                    <SelectTrigger className="bg-slate-800/50 border-slate-700 text-white">
                                        <SelectValue />
                                    </SelectTrigger>
                                    <SelectContent>
                                        {STATUS_OPTIONS.map(s => (
                                            <SelectItem key={s.value} value={s.value}>{s.label}</SelectItem>
                                        ))}
                                    </SelectContent>
                                </Select>
                            </div>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">IP Address</Label>
                                <Input
                                    value={form.ip_address}
                                    onChange={e => setForm({ ...form, ip_address: e.target.value })}
                                    className="bg-slate-800/50 border-slate-700 text-white font-mono"
                                    placeholder="10.0.0.1"
                                />
                            </div>
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Internal IP</Label>
                                <Input
                                    value={form.internal_ip}
                                    onChange={e => setForm({ ...form, internal_ip: e.target.value })}
                                    className="bg-slate-800/50 border-slate-700 text-white font-mono"
                                    placeholder="192.168.1.100"
                                />
                            </div>
                        </div>
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Hostname</Label>
                            <Input
                                value={form.hostname}
                                onChange={e => setForm({ ...form, hostname: e.target.value })}
                                className="bg-slate-800/50 border-slate-700 text-white font-mono"
                                placeholder="c2.example.com"
                            />
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Provider</Label>
                                <Input
                                    value={form.provider}
                                    onChange={e => setForm({ ...form, provider: e.target.value })}
                                    className="bg-slate-800/50 border-slate-700 text-white"
                                    placeholder="AWS, Azure, DO…"
                                />
                            </div>
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Region</Label>
                                <Input
                                    value={form.region}
                                    onChange={e => setForm({ ...form, region: e.target.value })}
                                    className="bg-slate-800/50 border-slate-700 text-white"
                                    placeholder="us-east-1"
                                />
                            </div>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">OS</Label>
                                <Input
                                    value={form.os}
                                    onChange={e => setForm({ ...form, os: e.target.value })}
                                    className="bg-slate-800/50 border-slate-700 text-white"
                                    placeholder="Ubuntu 22.04"
                                />
                            </div>
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Point of Presence</Label>
                                <Input
                                    value={form.point_of_presence}
                                    onChange={e => setForm({ ...form, point_of_presence: e.target.value })}
                                    className="bg-slate-800/50 border-slate-700 text-white"
                                    placeholder="NYC, London datacenter…"
                                />
                            </div>
                        </div>
                        <div className="grid grid-cols-2 gap-3 items-end">
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Expires / renews</Label>
                                <Input type="date" value={form.expires_on}
                                    onChange={e => setForm({ ...form, expires_on: e.target.value })}
                                    className="bg-slate-800/50 border-slate-700 text-white" />
                            </div>
                            <label className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/50 px-3 h-9 text-sm text-slate-300">
                                Auto-renew
                                <Switch checked={form.auto_renew} onCheckedChange={v => setForm({ ...form, auto_renew: v })} />
                            </label>
                        </div>
                        <CostFields amount={form.cost_amount} period={form.cost_period} currency={currency}
                            onAmount={v => setForm({ ...form, cost_amount: v })} onPeriod={v => setForm({ ...form, cost_period: v })}
                            fieldClass="bg-slate-800/50 border-slate-700 text-white" />
                        {form.status === 'BURNED' && (
                            <div className="grid grid-cols-3 gap-3 rounded-lg border border-red-500/20 bg-red-500/5 p-3">
                                <div className="space-y-2">
                                    <Label className="text-slate-300 text-sm">Burned on</Label>
                                    <Input type="date" value={form.burned_on} onChange={e => setForm({ ...form, burned_on: e.target.value })}
                                        className="bg-slate-800/50 border-slate-700 text-white" />
                                </div>
                                <div className="space-y-2 col-span-2">
                                    <Label className="text-slate-300 text-sm">Reason</Label>
                                    <Input value={form.burned_reason} onChange={e => setForm({ ...form, burned_reason: e.target.value })}
                                        className="bg-slate-800/50 border-slate-700 text-white" placeholder="Caught by EDR, IP blocklisted…" />
                                </div>
                            </div>
                        )}
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Notes</Label>
                            <Textarea
                                value={form.notes}
                                onChange={e => setForm({ ...form, notes: e.target.value })}
                                className="bg-slate-800/50 border-slate-700 text-white min-h-[80px]"
                                placeholder="Additional details, purpose, configuration…"
                            />
                        </div>
                        <div className="flex justify-end gap-2 pt-2">
                            <Button type="button" variant="outline" onClick={closeDialog} className="border-slate-700 text-slate-300 hover:bg-slate-800">Cancel</Button>
                            <Button type="submit" disabled={createItem.isPending || updateItem.isPending} className="bg-primary hover:bg-primary/90 text-white">
                                {(createItem.isPending || updateItem.isPending) ? <><Spinner className="mr-2" /> {editingId ? 'Saving…' : 'Creating…'}</> : (editingId ? 'Save Changes' : 'Create')}
                            </Button>
                        </div>
                    </form>
                </DialogContent>
            </Dialog>


            <ConfirmDialog />
        </DashboardLayout>
    );
}
