'use client';

/**
 * Presentational pieces shared by the asset detail page and the asset detail
 * sheet (see `use-asset-detail.tsx` for the pattern). Each renders content
 * only; the views wrap them in a Card section or a CollapsibleSection.
 * `compact` is the sheet's denser sizing.
 */

import { useState, type ComponentType } from 'react';
import Link from 'next/link';
import { toast } from 'sonner';
import {
    Bug, CheckCircle, CheckSquare, Clock, Copy, ExternalLink, EyeOff, History, Key, Link2, Lock, Plus, Radar, Shield,
    Skull, Sparkles, StickyNote, User, X,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Separator } from '@/components/ui/separator';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import { InlineTextField } from '@/components/ui/inline/inline-text-field';
import { InlineMarkdownField } from '@/components/ui/inline/inline-markdown-field';
import { InlineComboboxField, type InlineComboboxOption } from '@/components/ui/inline/inline-combobox-field';
import { MetaCreator, MetaDate, MetaRow } from '@/components/engagements/detail-sheet-parts';
import { CleanupDetailModal } from '@/components/engagements/cleanup-detail-modal';
import DiscussionSection from '@/components/discussions/discussion-section';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import type { AssignedUser } from '@/lib/hooks/use-engagements';
import type { FindingListItem } from '@/lib/hooks/use-findings';
import { useAssetSeenBefore, type AssetSeenBeforeRow } from '@/lib/hooks/use-asset-seen-before';
import { useAuthStore } from '@/stores/auth-store';
import { buildAssetContext } from '@/lib/ai-entity-context';
import { copyText } from '@/lib/clipboard';
import { activate } from '@/lib/a11y';
import { SEVERITY_BADGE } from '@/lib/severity';
import { cn, parseDateOnly, pluralize } from '@/lib/utils';
import { formatDate } from '@/lib/dates';
import { ENGAGEMENT_STATUS_LABELS } from '@/lib/engagement-status';
import type { Asset, AssetPort } from '@/lib/types';
import {
    assetPorts, assetTestcases, assetVaultItems, assetCleanups,
    type AssetCleanupRef, type AssetStatusField, type NewAssetPort, type SaveAssetField, type ServiceNowCi,
} from './use-asset-detail';

// ── Header fields ────────────────────────────────────────────────────

interface FieldProps {
    asset: Asset;
    canEdit: boolean;
    saveField: SaveAssetField;
}

export function AssetNameField({ asset, canEdit, saveField, className }: FieldProps & { className: string }) {
    return (
        <InlineTextField
            value={asset.name}
            canEdit={canEdit}
            onSave={(v) => saveField({ name: v })}
            className={className}
            placeholder="Asset name"
        />
    );
}

/** Asset types are configurable; a record stores the type's name. */
export function AssetTypeField({ asset, canEdit, saveField }: FieldProps) {
    const { data: assetTypes = [] } = useConfigurableTypes('asset');
    const options: InlineComboboxOption[] = assetTypes.map((t) => ({ value: t.name, label: t.name, color: t.color }));
    return (
        <InlineComboboxField
            value={asset.asset_type}
            options={options}
            canEdit={canEdit}
            onSave={(v) => saveField({ asset_type: v })}
            placeholder="Search types…"
        />
    );
}

/** Identifier (inline-editable) with a copy-to-clipboard button. */
export function AssetIdentifierField({ asset, canEdit, saveField }: FieldProps) {
    return (
        <span className="inline-flex items-center gap-1">
            <InlineTextField
                value={asset.identifier}
                canEdit={canEdit}
                onSave={(v) => saveField({ identifier: v })}
                className="text-xs font-mono text-pink-400 bg-slate-800/60 px-2 py-0.5 rounded border border-slate-700/50"
                placeholder="Identifier"
            />
            <button aria-label="Copy to clipboard"
                type="button"
                className="p-1 rounded text-slate-500 hover:text-pink-300 hover:bg-slate-700/60 transition-colors"
                title="Copy to clipboard"
                onClick={async () => {
                    if (await copyText(asset.identifier)) {
                        toast.success('Copied to clipboard', { description: asset.identifier });
                    }
                }}
            >
                <Copy className="h-3 w-3" />
            </button>
        </span>
    );
}

// ── Description / internal notes ─────────────────────────────────────

const MARKDOWN_EMPTY_TEXT = {
    description: 'Double-click to add a description…',
    notes: 'Double-click to add internal notes…',
} as const;

/** One AI-assisted markdown field of the asset. */
export function AssetMarkdownField({ asset, field, canEdit, saveField, previewWrapperClassName }: FieldProps & {
    field: 'description' | 'notes';
    previewWrapperClassName?: string;
}) {
    return (
        <InlineMarkdownField
            value={asset[field] || ''}
            canEdit={canEdit}
            onSave={(v) => saveField({ [field]: v })}
            resourceType="asset"
            resourceId={asset.id}
            field={field}
            engagementId={asset.engagement_id}
            fieldContext={{ resourceType: 'asset', fieldName: field, entityContext: buildAssetContext(asset) }}
            previewWrapperClassName={previewWrapperClassName}
            emptyText={MARKDOWN_EMPTY_TEXT[field]}
        />
    );
}

// ── Status toggles ───────────────────────────────────────────────────

interface StatusToggle {
    field: AssetStatusField;
    label: string;
    /** The page's longer label. */
    pageLabel: string;
    icon: ComponentType<{ className?: string }>;
    iconClass?: string;
    activeClass: string;
    switchClass: string;
    sub: string;
}

function statusToggles(asset: Asset): StatusToggle[] {
    return [
        {
            field: 'is_scanned', label: 'Scanned', pageLabel: 'Port Scanned', icon: Radar, iconClass: asset.is_scanned ? 'animate-pulse' : undefined,
            activeClass: 'bg-blue-500/10 border-blue-500/30 text-blue-400', switchClass: 'bg-blue-500',
            sub: asset.is_scanned ? 'Scanned' : 'Not scanned',
        },
        {
            field: 'is_pwned', label: 'Pwned', pageLabel: 'Pwned', icon: Skull, iconClass: asset.is_pwned ? 'animate-bounce' : undefined,
            activeClass: 'bg-red-500/10 border-red-500/30 text-red-400', switchClass: 'bg-red-500',
            sub: asset.is_pwned ? 'Compromised' : 'Not compromised',
        },
        {
            field: 'in_scope', label: 'In Scope', pageLabel: 'In Scope', icon: asset.in_scope ? CheckCircle : EyeOff,
            activeClass: 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400', switchClass: 'bg-emerald-500',
            sub: asset.in_scope ? 'Within scope' : 'Out of scope',
        },
    ];
}

/** Scanned / Pwned / In Scope: switch rows on the page, a 3-up grid in the sheet. */
export function AssetStatusToggles({ asset, canEdit, onToggle, compact }: {
    asset: Asset;
    canEdit: boolean;
    onToggle: (field: AssetStatusField) => void;
    compact?: boolean;
}) {
    const toggles = statusToggles(asset);
    const buttonClass = (active: boolean, t: StatusToggle) => cn(
        'rounded-lg border transition-all',
        active ? t.activeClass : 'bg-slate-800/30 border-slate-700/50 text-slate-500',
        canEdit && 'hover:brightness-125 cursor-pointer',
        !canEdit && 'cursor-default opacity-80',
    );

    if (compact) {
        return (
            <div className="grid grid-cols-3 gap-2">
                {toggles.map((t) => (
                    <button
                        key={t.field}
                        onClick={() => canEdit && onToggle(t.field)}
                        disabled={!canEdit}
                        className={cn('flex flex-col items-center gap-1 p-3 text-center', buttonClass(asset[t.field], t))}
                    >
                        <t.icon className="h-4 w-4" />
                        <span className="text-[10px] font-bold uppercase tracking-wider">{t.label}</span>
                        <span className="text-[8px] opacity-60 leading-tight">{t.sub}</span>
                    </button>
                ))}
            </div>
        );
    }
    return (
        <>
            {toggles.map((t) => {
                const active = asset[t.field];
                return (
                    <button
                        key={t.field}
                        onClick={() => canEdit && onToggle(t.field)}
                        disabled={!canEdit}
                        className={cn('w-full flex items-center gap-3 p-2.5 text-left', buttonClass(active, t))}
                    >
                        <t.icon className={cn('h-4 w-4 shrink-0', t.iconClass)} />
                        <div className="flex-1 min-w-0">
                            <p className="text-xs font-bold">{t.pageLabel}</p>
                            <p className="text-[9px] opacity-60">{t.sub}</p>
                        </div>
                        <div className={cn('h-4 w-8 rounded-full transition-colors relative shrink-0', active ? t.switchClass : 'bg-slate-700')}>
                            <div className={cn('absolute top-0.5 h-3 w-3 rounded-full bg-white transition-transform', active ? 'translate-x-4' : 'translate-x-0.5')} />
                        </div>
                    </button>
                );
            })}
        </>
    );
}

// ── Ports ────────────────────────────────────────────────────────────

/** Inline add-port form. Owns its field state; it unmounts (and so resets)
 *  when the view closes it after a successful add. */
export function AssetAddPortForm({ onAdd, isPending, compact }: {
    onAdd: (port: NewAssetPort) => Promise<boolean>;
    isPending: boolean;
    compact?: boolean;
}) {
    const [portNumber, setPortNumber] = useState('');
    const [protocol, setProtocol] = useState<'TCP' | 'UDP'>('TCP');
    const [serviceName, setServiceName] = useState('');
    const submit = async () => {
        if (!portNumber) return;
        const ok = await onAdd({ port_number: parseInt(portNumber), protocol, service_name: serviceName || undefined });
        if (ok) { setPortNumber(''); setProtocol('TCP'); setServiceName(''); }
    };
    const h = compact ? 'h-7' : 'h-8';
    const portInput = (
        <Input
            type="number" placeholder={compact ? 'Port' : 'e.g. 443'} min={1} max={65535}
            value={portNumber}
            onChange={(e) => setPortNumber(e.target.value)}
            className={cn(compact ? 'w-20' : 'w-24', h, 'text-xs bg-slate-900 border-slate-700 text-white')}
        />
    );
    const protocolSelect = (
        <Select value={protocol} onValueChange={(v: 'TCP' | 'UDP') => setProtocol(v)}>
            <SelectTrigger className={cn(compact ? 'w-20' : 'w-24', h, 'text-xs bg-slate-900 border-slate-700 text-white')}>
                <SelectValue />
            </SelectTrigger>
            <SelectContent className="bg-slate-900 border-slate-700">
                <SelectItem value="TCP">TCP</SelectItem>
                <SelectItem value="UDP">UDP</SelectItem>
            </SelectContent>
        </Select>
    );
    const serviceInput = (
        <Input
            placeholder={compact ? 'Service' : 'e.g. https'}
            value={serviceName}
            onChange={(e) => setServiceName(e.target.value)}
            className={cn(compact && 'flex-1', h, 'text-xs bg-slate-900 border-slate-700 text-white')}
        />
    );
    const submitButton = (
        <Button
            size="sm" className={cn(h, 'text-xs bg-primary hover:bg-primary/90', compact ? 'w-full' : 'px-4')}
            disabled={!portNumber || isPending}
            onClick={submit}
        >
            {isPending ? <Spinner size="xs" className="mr-1" /> : <Plus className="h-3 w-3 mr-1" />}
            {compact ? 'Add Port' : 'Add'}
        </Button>
    );

    if (compact) {
        return (
            <div className="mb-3 p-3 rounded-lg bg-slate-900/40 border border-slate-800/60 space-y-2">
                <div className="flex gap-2">{portInput}{protocolSelect}{serviceInput}</div>
                {submitButton}
            </div>
        );
    }
    const label = (text: string) => <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">{text}</span>;
    return (
        <div className="mb-4 p-4 rounded-lg bg-slate-950/40 border border-slate-800/60 space-y-3">
            <div className="flex gap-3 items-end">
                <div className="flex flex-col gap-1">{label('Port')}{portInput}</div>
                <div className="flex flex-col gap-1">{label('Protocol')}{protocolSelect}</div>
                <div className="flex flex-col gap-1 flex-1">{label('Service')}{serviceInput}</div>
                {submitButton}
            </div>
        </div>
    );
}

const PORT_STATE_BADGE: Record<string, string> = {
    OPEN: 'bg-green-500/10 text-green-400',
    FILTERED: 'bg-yellow-500/10 text-yellow-400',
};

/** Ports by number: a grid on the page, a scrolling list in the sheet. */
export function AssetPortList({ asset, canEdit, onRemove, compact }: {
    asset: Asset;
    canEdit: boolean;
    onRemove: (port: AssetPort) => void;
    compact?: boolean;
}) {
    const ports = assetPorts(asset);
    if (ports.length === 0) {
        return (
            <div className={cn('text-slate-500 italic text-center border border-dashed border-slate-800 rounded-lg', compact ? 'text-[10px] p-3' : 'text-sm p-6')}>
                {compact ? 'No ports defined' : 'No ports defined for this asset'}
            </div>
        );
    }
    return (
        <div className={compact ? 'space-y-1.5 max-h-48 overflow-y-auto' : 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2'}>
            {ports.map((port) => (
                <div
                    key={port.id}
                    className={cn(
                        'flex items-center justify-between rounded-lg border border-slate-800/60 group transition-colors',
                        compact ? 'p-2 bg-slate-900/40 hover:border-slate-700' : 'p-3 bg-slate-950/40 hover:border-cyan-500/20',
                    )}
                >
                    <div className={cn('flex items-center min-w-0', compact ? 'gap-2' : 'gap-3')}>
                        <span className={cn('font-mono font-bold text-cyan-400', compact ? 'text-xs' : 'text-sm')}>{port.port_number}</span>
                        <span className={cn('text-slate-500 uppercase', compact ? 'text-[9px]' : 'text-[10px] font-medium')}>{port.protocol}</span>
                        {port.service_name && <span className={cn('truncate', compact ? 'text-[10px] text-slate-400' : 'text-xs text-slate-300')}>{port.service_name}</span>}
                        {port.version && <span className={cn('text-slate-600 truncate', compact ? 'text-[9px]' : 'text-[10px]')}>{port.version}</span>}
                    </div>
                    <div className={cn('flex items-center', compact ? 'gap-1.5' : 'gap-2')}>
                        <Badge
                            variant="outline"
                            className={cn(
                                'border-none uppercase font-bold py-0',
                                compact ? 'text-[8px] px-1 h-4' : 'text-[9px] px-1.5 h-5',
                                PORT_STATE_BADGE[port.state] ?? 'bg-red-500/10 text-red-400',
                            )}
                        >
                            {port.state}
                        </Badge>
                        {canEdit && (
                            <button aria-label="Remove port"
                                onClick={() => onRemove(port)}
                                className="opacity-0 group-hover:opacity-100 text-slate-600 hover:text-red-400 transition-all"
                            >
                                <X className={compact ? 'h-3 w-3' : 'h-3.5 w-3.5'} />
                            </button>
                        )}
                    </div>
                </div>
            ))}
        </div>
    );
}

// ── ServiceNow CMDB ──────────────────────────────────────────────────

/** The servicenow-cmdb plugin's matching configuration items. The views
 *  render the section only while loading or when there are items. */
export function AssetServiceNowItems({ items, loading }: { items: ServiceNowCi[]; loading: boolean }) {
    if (loading) {
        return (
            <div className="flex items-center justify-center py-4">
                <Spinner className="text-primary" />
            </div>
        );
    }
    const fact = (label: string, value?: string) => value
        ? <span className="text-slate-400"><span className="text-slate-500">{label}:</span> {value}</span>
        : null;
    return (
        <div className="space-y-2">
            {items.map((ci, idx) => (
                <div key={ci.sys_id || idx} className="p-3 bg-slate-900/40 rounded-lg border border-slate-800/60 hover:border-orange-500/30 transition-colors space-y-1.5">
                    <div className="flex items-center justify-between">
                        <span className="text-sm font-bold text-white">{ci.name || 'Unnamed CI'}</span>
                        <a
                            href={ci.link}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="flex items-center gap-1 text-[10px] text-orange-400 hover:text-orange-300 font-medium transition-colors"
                        >
                            <ExternalLink className="h-3 w-3" />
                            Open in ServiceNow
                        </a>
                    </div>
                    <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px]">
                        {fact('Class', ci.class)}
                        {fact('IP', ci.ip_address)}
                        {fact('FQDN', ci.fqdn)}
                        {fact('Status', ci.status)}
                        {fact('OS', ci.os && `${ci.os}${ci.os_version ? ` ${ci.os_version}` : ''}`)}
                        {fact('Location', ci.location)}
                        {fact('Company', ci.company)}
                    </div>
                </div>
            ))}
        </div>
    );
}

// ── Linked resources ─────────────────────────────────────────────────

/** The "+ Link" button the views put in the Linked Resources header. */
export function AssetLinkButton({ onClick }: { onClick: () => void }) {
    return (
        <Button
            variant="ghost"
            size="sm"
            className="h-6 px-2 text-[10px] text-indigo-400 hover:text-indigo-300 hover:bg-primary/10 gap-1"
            onClick={onClick}
        >
            <Link2 className="h-3 w-3" />
            + Link
        </Button>
    );
}

const ROW = 'flex items-center gap-2 p-2 bg-slate-900/40 rounded-lg border border-slate-800/60 transition-colors';

function GroupHeading({ title, count }: { title: string; count: number }) {
    return (
        <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest mb-2">
            {title} {count > 0 && <span className="text-slate-600 ml-1">({count})</span>}
        </h4>
    );
}

/** Associated findings (always, with an empty state), then the linked test
 *  cases, vault items, cleanup artifacts and — when passed — notes, each
 *  group only when non-empty. Owns the cleanup-artifact detail dialog. */
export function AssetLinkedResources({ asset, engagementId, findings, notes, onNavigate, returnTab = 'assets' }: {
    asset: Asset;
    engagementId: string;
    findings: Pick<FindingListItem, 'id' | 'title' | 'severity'>[];
    /** Linked notes as a group here (the sheet shows them in their own section). */
    notes?: { id: string; title: string }[];
    /** Called when a row navigates away (the sheet closes itself). */
    onNavigate?: () => void;
    /** The engagement tab Back leads to from a linked record. */
    returnTab?: string;
}) {
    const [viewCleanup, setViewCleanup] = useState<AssetCleanupRef | null>(null);
    const testcases = assetTestcases(asset);
    const vaultItems = assetVaultItems(asset);
    const cleanups = assetCleanups(asset);
    const noteRows = notes ?? [];

    return (
        <>
            <div>
                <GroupHeading title="Associated Findings" count={findings.length} />
                <div className="space-y-1.5 max-h-40 overflow-y-auto">
                    {findings.length > 0 ? findings.map((finding) => (
                        <Link
                            key={finding.id}
                            href={`/findings/${finding.id}?engagementId=${engagementId}&tab=${returnTab}`}
                            onClick={onNavigate}
                            className={cn(ROW, 'justify-between hover:border-slate-700 group')}
                        >
                            <div className="flex items-center gap-2 min-w-0">
                                <Badge className={cn('text-[8px] uppercase font-bold border px-1 py-0 h-4 shrink-0', SEVERITY_BADGE[finding.severity] || SEVERITY_BADGE.INFO)}>
                                    {finding.severity}
                                </Badge>
                                <span className="text-xs font-bold text-white group-hover:text-primary transition-colors truncate" title={finding.title}>{finding.title}</span>
                            </div>
                        </Link>
                    )) : (
                        <div className="text-[10px] text-slate-500 italic p-3 text-center border border-dashed border-slate-800 rounded-lg">
                            No findings linked
                        </div>
                    )}
                </div>
            </div>

            {testcases.length > 0 && (
                <>
                    <Separator className="bg-slate-800/60" />
                    <div>
                        <GroupHeading title="Linked Test Cases" count={testcases.length} />
                        <div className="space-y-1.5 max-h-40 overflow-y-auto">
                            {testcases.map((tc) => (
                                <Link
                                    key={tc.id}
                                    href={`/testcases/${tc.id}?engagementId=${engagementId}&tab=${returnTab}`}
                                    onClick={onNavigate}
                                    className={cn(ROW, 'hover:border-emerald-500/30 group')}
                                >
                                    <CheckSquare className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
                                    <span className="text-xs font-bold text-white group-hover:text-emerald-300 truncate" title={tc.title}>{tc.title}</span>
                                </Link>
                            ))}
                        </div>
                    </div>
                </>
            )}

            {vaultItems.length > 0 && (
                <>
                    <Separator className="bg-slate-800/60" />
                    <div>
                        <GroupHeading title="Linked Vault Items" count={vaultItems.length} />
                        <div className="space-y-1.5">
                            {vaultItems.map((vi) => (
                                <Link
                                    key={vi.id}
                                    href={`/engagements/${engagementId}?tab=vault`}
                                    onClick={onNavigate}
                                    className={cn(ROW, 'hover:border-amber-500/30 group')}
                                >
                                    {vi.item_type === 'CREDENTIAL' ? <Lock className="h-3.5 w-3.5 text-amber-400 shrink-0" />
                                        : vi.item_type === 'KEY' ? <Key className="h-3.5 w-3.5 text-primary shrink-0" />
                                            : <Shield className="h-3.5 w-3.5 text-emerald-400 shrink-0" />}
                                    <span className="text-xs font-bold text-white group-hover:text-amber-300 truncate" title={vi.name}>{vi.name}</span>
                                </Link>
                            ))}
                        </div>
                    </div>
                </>
            )}

            {cleanups.length > 0 && (
                <>
                    <Separator className="bg-slate-800/60" />
                    <div>
                        <GroupHeading title="Cleanup Artifacts" count={cleanups.length} />
                        <div className="space-y-1.5">
                            {cleanups.map((ca) => (
                                <div key={ca.id} {...activate(() => setViewCleanup(ca))} className={cn(ROW, 'justify-between cursor-pointer hover:border-lime-500/30 hover:bg-lime-500/5')}>
                                    <div className="flex items-center gap-2 min-w-0">
                                        <Sparkles className="h-3.5 w-3.5 text-lime-400 shrink-0" />
                                        <span className="text-xs font-bold text-white truncate" title={ca.title}>{ca.title}</span>
                                    </div>
                                    <Badge variant="outline" className={cn(
                                        'text-[8px] px-1 py-0 h-4 border-none uppercase font-bold shrink-0',
                                        ca.status === 'CLEANED' ? 'bg-green-500/10 text-green-400' : 'bg-amber-500/10 text-amber-400'
                                    )}>
                                        {ca.status}
                                    </Badge>
                                </div>
                            ))}
                        </div>
                    </div>
                </>
            )}

            {noteRows.length > 0 && (
                <>
                    <Separator className="bg-slate-800/60" />
                    <div>
                        <GroupHeading title="Linked Notes" count={noteRows.length} />
                        <div className="space-y-1.5">
                            {noteRows.map((note) => (
                                <Link
                                    key={note.id}
                                    href={`/engagements/${engagementId}?tab=notes&noteId=${note.id}`}
                                    onClick={onNavigate}
                                    className={cn(ROW, 'hover:border-teal-500/30 group')}
                                >
                                    <StickyNote className="h-3.5 w-3.5 text-teal-400 shrink-0" />
                                    <span className="text-xs font-medium text-slate-300 group-hover:text-teal-300 truncate" title={note.title}>{note.title}</span>
                                </Link>
                            ))}
                        </div>
                    </div>
                </>
            )}

            <CleanupDetailModal
                artifact={viewCleanup}
                open={!!viewCleanup}
                onOpenChange={(o) => !o && setViewCleanup(null)}
            />
        </>
    );
}

// ── Seen before ──────────────────────────────────────────────────────

function engagementDates(r: AssetSeenBeforeRow): string {
    const start = r.start_date ? formatDate(parseDateOnly(r.start_date)) : '';
    const end = r.end_date ? formatDate(parseDateOnly(r.end_date)) : '';
    if (start && end) return `${start} – ${end}`;
    return start || (end ? `until ${end}` : 'No dates');
}

/** Other engagements (that the viewer can see) where the same host or
 *  domain appeared, matched on the trimmed, case-insensitive identifier
 *  (GET /assets/{id}/seen-before): client, dates, whether it was pwned
 *  there and its finding count there. */
export function AssetSeenBefore({ asset, onNavigate }: {
    asset: Asset;
    /** Called when a row navigates away (the sheet closes itself). */
    onNavigate?: () => void;
}) {
    const q = useAssetSeenBefore(asset.id);
    if (q.isLoading) {
        return <div className="flex justify-center py-6"><Spinner className="text-muted-foreground" /></div>;
    }
    if (q.isError) {
        return <QueryError compact title="Couldn't load other engagements" error={q.error} onRetry={() => { void q.refetch(); }} />;
    }
    const items = q.data?.items ?? [];
    if (items.length === 0) {
        return (
            <p className="text-sm text-muted-foreground italic py-2">
                Not seen in any other engagement you can view.
            </p>
        );
    }
    return (
        <>
        <ul className="space-y-2">
            {items.map(r => (
                <li key={r.asset_id} className="flex flex-wrap items-center gap-x-4 gap-y-1 p-3 rounded-lg border border-border bg-secondary/30">
                    <div className="min-w-0 flex-1">
                        <Link href={`/engagements/${r.engagement_id}`} onClick={onNavigate}
                            className="font-semibold text-foreground hover:text-primary hover:underline truncate block">
                            {r.engagement_name}
                        </Link>
                        <p className="text-xs text-muted-foreground truncate">
                            {r.client_name || 'No client'} · {engagementDates(r)}
                            {' · '}{ENGAGEMENT_STATUS_LABELS[r.engagement_status] ?? r.engagement_status}
                        </p>
                    </div>
                    {r.is_pwned ? (
                        <Badge variant="outline" className="bg-red-500/10 text-red-400 border-red-500/30 text-[10px] gap-1">
                            <Skull className="h-3 w-3" aria-hidden /> Pwned
                        </Badge>
                    ) : (
                        <Badge variant="outline" className="text-muted-foreground border-border text-[10px]">Not pwned</Badge>
                    )}
                    {r.finding_count !== null && (
                        <span className="inline-flex items-center gap-1 text-xs text-muted-foreground tabular-nums"
                            title="Findings on this asset in that engagement">
                            <Bug className="h-3 w-3" aria-hidden /> {r.finding_count} {pluralize(r.finding_count, 'finding')}
                        </span>
                    )}
                    <Link href={`/assets/${r.asset_id}?engagementId=${r.engagement_id}`} onClick={onNavigate}
                        className="text-xs text-primary hover:underline inline-flex items-center gap-1">
                        <History className="h-3 w-3" aria-hidden /> Open asset
                    </Link>
                </li>
            ))}
        </ul>
        {(q.data?.total ?? 0) > items.length && (
            <p className="mt-2 text-xs text-muted-foreground">
                Showing the {items.length} most recent of {q.data?.total} engagements; older ones aren&apos;t listed.
            </p>
        )}
        </>
    );
}

// ── Metadata ─────────────────────────────────────────────────────────

/** Created By / Added / Updated rows. */
export function AssetMetadata({ asset, users }: { asset: Asset; users?: AssignedUser[] }) {
    return (
        <>
            <MetaRow icon={User} label="Created By">
                <MetaCreator
                    users={users}
                    id={asset.created_by}
                    username={asset.created_by_username}
                    fullName={asset.created_by_full_name}
                />
            </MetaRow>
            <MetaRow icon={Clock} label="Added"><MetaDate value={asset.created_at} /></MetaRow>
            {asset.updated_at && (
                <MetaRow icon={Clock} label="Updated"><MetaDate value={asset.updated_at} /></MetaRow>
            )}
        </>
    );
}

// ── Discussion ───────────────────────────────────────────────────────

export function AssetDiscussion({ asset, users }: { asset: Asset; users?: AssignedUser[] }) {
    const { user } = useAuthStore();
    return (
        <DiscussionSection
            engagementId={asset.engagement_id}
            resourceType="asset"
            resourceId={asset.id}
            currentUserId={user?.id}
            users={users}
        />
    );
}
