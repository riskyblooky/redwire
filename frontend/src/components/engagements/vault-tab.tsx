'use client';

import { QueryError } from '@/components/ui/query-error';
import { EmptyState } from '@/components/ui/empty-state';
import { readPref, writePref } from '@/lib/prefs';
import { useState, useEffect, useMemo } from 'react';
import { useVaultItem, useVaultItemsPage, useVaultFacets, useCreateVaultItem, useUpdateVaultItem, useDeleteVaultItem, revealVaultItem, downloadVaultFile, VaultItem, VaultItemReveal, useLinkVaultToFinding, useUnlinkVaultFromFinding, useLinkVaultToTestCase, useUnlinkVaultFromTestCase, useLinkVaultToAsset, useUnlinkVaultFromAsset } from '@/lib/hooks/use-vault';
import { ResultCount } from '@/components/ui/result-count';
import { ListPagination } from '@/components/ui/list-pagination';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { type ParamSpec } from '@/lib/list-params';
import { useCheckPassword, useLookupHash } from '@/lib/hooks/use-wordlist';
import { useEngagementNoteLinks } from '@/lib/hooks/use-notes';
import { toast } from 'sonner';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { FileDropzone, SelectedFileCard } from '@/components/ui/file-dropzone';
import { useUploadLimits } from '@/lib/hooks/use-upload-limits';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import {
    Lock,
    Key,
    Shield,
    Eye,
    EyeOff,
    Copy,
    Trash2,
    Plus,
    MoreVertical,
    Download,
    Search,
    Check,
    CheckCircle,
    AlertCircle,
    X,
    FileKey,
    Bug,
    CheckSquare,
    XCircle,
    StickyNote,
    Zap,
    AlertTriangle,
    Hash,
    LayoutGrid,
    List,
    ArrowUpDown,
    Server,
    Target,
    Link2,
} from 'lucide-react';
import { apiErrorMessage } from '@/lib/api';
import { parseUTCDate } from '@/lib/utils';
import { Tabs } from '@/components/ui/tabs';
import { SubTabsList, SubTabsTrigger } from '@/components/ui/sub-tabs';
import { LinkTooltip } from '@/components/ui/link-tooltip';
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useCanEdit, useCanDelete, usePermission } from '@/lib/hooks/use-permissions';
import { useCreateParam } from '@/lib/hooks/use-create-param';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { UserAvatar } from '@/components/ui/user-avatar';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { SprayTracker } from './spray-tracker';
import { LinkEntityDialog, LinkedIdMap, LinkResourceType } from '@/components/ui/link-entity-dialog';
import { ChainLinksDialog } from '@/components/engagements/chain-links-section';
import { GitBranch } from 'lucide-react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useEngagement, useEngagementCounts } from '@/lib/hooks/use-engagements';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';
import { useRecordVisit } from '@/lib/hooks/use-recents';
import { PinButton, PinMenuItem } from '@/components/layout/pin-button';
import { copyText } from '@/lib/clipboard';
import { downloadBlob } from '@/lib/download';
import { Spinner } from '@/components/ui/spinner';
import { CardGridSkeleton, TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { submitOnEnter } from '@/lib/submit-on-enter';
import { formatDateTime } from '@/lib/dates';
import { track } from '@/lib/usage-features';
import { afterMenuClose } from '@/lib/after-menu-close';

interface VaultTabProps {
    engagementId: string;
}

/** Props shared by the tile card and the table row of one vault item. */
interface VaultItemViewProps {
    item: VaultItem & { _noteCount?: number };
    engagementId: string;
    getItemIcon: (type: string) => React.ReactNode;
    handleDeleteItem: (id: string) => void;
    togglePassword: (id: string) => void;
    copyToClipboard: (text: string, id: string) => void;
    revealedItems: Record<string, VaultItemReveal | undefined>;
    revealAndGet: (id: string) => Promise<VaultItemReveal | null>;
    copiedId: string | null;
    handleSecureDownload: (itemId: string, filename: string) => void;
    onEdit: (item: VaultItem) => void;
    onLink: (item: VaultItem) => void;
    /** For the pin's second line. */
    engagementName?: string;
}

const VaultItemCard = ({
    item,
    engagementId,
    getItemIcon,
    handleDeleteItem,
    togglePassword,
    copyToClipboard,
    revealedItems,
    revealAndGet,
    copiedId,
    handleSecureDownload,
    onEdit,
    onLink,
    engagementName,
}: VaultItemViewProps) => {
    const canDeleteVault = useCanDelete(engagementId, 'vault', item.created_by);
    const canEditVault = useCanEdit(engagementId, 'vault', item.created_by);
    const [chainOpen, setChainOpen] = useState(false);
    const noteCount = item._noteCount || 0;

    // GHSA-fp69-w2mg-4pqp: ``item`` carries metadata only; the
    // decrypted plaintext lives in ``revealedItems[item.id]`` after the
    // user toggles the eye. Until then, password renders as bullets and
    // username renders as "USER SET" (or empty if has_username is
    // false). The hash-shape badge is driven by the server-computed
    // ``item.password_looks_like_hash`` so it doesn't force a reveal.
    const revealed = revealedItems[item.id];
    const isRevealed = !!revealed;

    // Wordlist check state
    const checkPassword = useCheckPassword();
    const lookupHash = useLookupHash();
    const [wordlistResult, setWordlistResult] = useState<'unchecked' | 'checking' | 'found' | 'safe'>('unchecked');
    const [crackResult, setCrackResult] = useState<{ status: 'idle' | 'cracking' | 'cracked' | 'not_found'; password?: string; hashType?: string; note?: string }>({ status: 'idle' });

    // Reveal-then-act helpers. Each callback triggers a reveal call if
    // the plaintext isn't already cached — the server dedups per
    // (user, item) over 5 minutes so we don't multiply audit rows for
    // rapid-fire interactions.
    const handleCheckWordlist = async () => {
        if (!item.has_password) return;
        setWordlistResult('checking');
        try {
            const data = await revealAndGet(item.id);
            if (!data?.password) {
                setWordlistResult('unchecked');
                return;
            }
            const res = await checkPassword.mutateAsync(data.password);
            setWordlistResult(res.found ? 'found' : 'safe');
        } catch {
            setWordlistResult('unchecked');
        }
    };

    const handleCrackHash = async () => {
        if (!item.has_password) return;
        setCrackResult({ status: 'cracking' });
        try {
            const data = await revealAndGet(item.id);
            if (!data?.password) {
                setCrackResult({ status: 'idle' });
                return;
            }
            const res = await lookupHash.mutateAsync(data.password);
            if (res.found) {
                setCrackResult({ status: 'cracked', password: res.password, hashType: res.hash_type });
            } else {
                setCrackResult({ status: 'not_found', note: res.note });
            }
        } catch {
            setCrackResult({ status: 'idle' });
        }
    };

    // Copy-to-clipboard helper that reveals first if needed. Routes
    // through the same reveal flow so a user clicking "copy password"
    // produces an audit row even if they never opened the eye.
    const handleCopyField = async (field: 'username' | 'password' | 'note', copiedKey: string) => {
        const data = revealed || (await revealAndGet(item.id));
        const value = data?.[field];
        if (value) copyToClipboard(value, copiedKey);
    };

    return (
        <Card key={item.id} className="border-slate-800 bg-slate-900/40 backdrop-blur-xs hover:border-indigo-500/30 transition-all duration-300 group overflow-hidden">
            <CardHeader className="p-4 pb-2">
                <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                        <div className="p-1.5 rounded-lg bg-slate-800 border border-slate-700">
                            {getItemIcon(item.item_type)}
                        </div>
                        <CardTitle className="text-sm font-bold text-white truncate max-w-[150px]">
                            {item.name}
                        </CardTitle>
                    </div>
                    <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                            <Button aria-label="More actions" variant="ghost" size="icon" className="h-8 w-8 text-slate-500 hover:text-white">
                                <MoreVertical className="h-4 w-4" />
                            </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent className="bg-slate-900 border-slate-800 text-white">
                            {canEditVault && (
                                <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={() => afterMenuClose(() => onEdit(item))}>
                                    <Plus className="h-4 w-4 mr-2" />
                                    Edit Details
                                </DropdownMenuItem>
                            )}
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={() => afterMenuClose(() => onLink(item))}>
                                <Link2 className="h-4 w-4 mr-2" />
                                Link Resources
                            </DropdownMenuItem>
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={() => afterMenuClose(() => setChainOpen(true))}>
                                <GitBranch className="h-4 w-4 mr-2" />
                                Attack Chain
                            </DropdownMenuItem>
                            <PinMenuItem kind="vault_item" id={item.id} label={item.name} engagementId={engagementId} engagementName={engagementName}
                                className="text-slate-300 focus:bg-slate-800/50 focus:text-white" />
                            {canDeleteVault && (
                                <DropdownMenuItem className="text-red-400 focus:bg-red-500/10 focus:text-red-400" onClick={() => afterMenuClose(() => handleDeleteItem(item.id))}>
                                    <Trash2 className="h-4 w-4 mr-2" />
                                    Delete Permanent
                                </DropdownMenuItem>
                            )}
                        </DropdownMenuContent>
                    </DropdownMenu>
                    <ChainLinksDialog open={chainOpen} onOpenChange={setChainOpen} engagementId={engagementId} entityType="vault_item" entityId={item.id} entityName={item.name} canEdit={canEditVault} />
                </div>
                <CardDescription className="text-[10px] text-slate-500 mt-1 flex items-center gap-1.5">
                    <TooltipProvider delayDuration={200}>
                        <Tooltip>
                            <TooltipTrigger asChild>
                                <span className="w-fit">
                                    <UserAvatar
                                        user={{
                                            id: item.created_by,
                                            username: item.created_by_username || 'System',
                                            profile_photo: item.created_by_profile_photo,
                                        }}
                                        className="h-4 w-4 text-[6px]"
                                    />
                                </span>
                            </TooltipTrigger>
                            <TooltipContent side="top">
                                <span className="text-xs">{item.created_by_username || 'System'}</span>
                            </TooltipContent>
                        </Tooltip>
                    </TooltipProvider>
                    • {formatDateTime(parseUTCDate(item.created_at))}
                </CardDescription>
            </CardHeader>

            <CardContent className="p-4 pt-2 space-y-4">
                {item.description && (
                    <p className="text-[11px] text-slate-400 line-clamp-2 italic">
                        "{item.description}"
                    </p>
                )}

                <div className="bg-slate-950/50 rounded-xl p-3 border border-slate-800/50 space-y-3">
                    {item.item_type === 'CREDENTIAL' && (
                        <>
                            <div className="flex items-center justify-between">
                                <span className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Username</span>
                                <div className="flex items-center gap-2">
                                    <span className="text-xs text-white font-medium">
                                        {isRevealed ? (revealed?.username || '—') : (item.has_username ? '•••' : '—')}
                                    </span>
                                    {item.has_username && (
                                        <Button aria-label="Copy"
                                            variant="ghost" size="icon" className="h-5 w-5 text-slate-500 p-0"
                                            onClick={() => handleCopyField('username', `${item.id}-usr`)}
                                            {...track('vault.copy')}
                                        >
                                            {copiedId === `${item.id}-usr` ? <Check className="h-3 w-3 text-emerald-500" /> : <Copy className="h-3 w-3" />}
                                        </Button>
                                    )}
                                </div>
                            </div>
                            <div className="flex items-center justify-between">
                                <span className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Password</span>
                                <div className="flex items-center gap-2">
                                    <span className="text-xs text-indigo-400 font-mono">
                                        {isRevealed ? (revealed?.password || '—') : (item.has_password ? '••••••••••••' : '—')}
                                    </span>
                                    <div className="flex items-center gap-1">
                                        <Button aria-label="Show or hide"
                                            variant="ghost" size="icon" className="h-5 w-5 text-slate-500 p-0"
                                            onClick={() => togglePassword(item.id)}
                                            disabled={!item.has_password && !item.has_username && !item.has_note}
                                            {...(isRevealed ? {} : track('vault.reveal'))}
                                        >
                                            {isRevealed ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
                                        </Button>
                                        {item.has_password && (
                                            <Button aria-label="Copy"
                                                variant="ghost" size="icon" className="h-5 w-5 text-slate-500 p-0"
                                                onClick={() => handleCopyField('password', `${item.id}-pwd`)}
                                                {...track('vault.copy')}
                                            >
                                                {copiedId === `${item.id}-pwd` ? <Check className="h-3 w-3 text-emerald-500" /> : <Copy className="h-3 w-3" />}
                                            </Button>
                                        )}
                                    </div>
                                </div>
                            </div>
                            {/* Wordlist Check / Hash Crack Actions */}
                            {item.has_password && (
                                <div className="flex flex-wrap items-center gap-1.5 mt-1">
                                    {/* Check against wordlist */}
                                    {wordlistResult === 'unchecked' && (
                                        <Button
                                            variant="outline" size="sm"
                                            className="h-6 text-[10px] px-2 border-slate-700 bg-slate-800/50 hover:bg-slate-700 text-slate-300"
                                            onClick={handleCheckWordlist}
                                        >
                                            <Zap className="h-3 w-3 mr-1" />
                                            Check Wordlist
                                        </Button>
                                    )}
                                    {wordlistResult === 'checking' && (
                                        <Badge className="bg-slate-800 text-slate-400 border-slate-700 text-[10px] gap-1">
                                            <Spinner size="xs" /> Checking…
                                        </Badge>
                                    )}
                                    {wordlistResult === 'found' && (
                                        <Badge className="bg-red-500/10 text-red-400 border-red-500/20 text-[10px] gap-1">
                                            <AlertTriangle className="h-3 w-3" /> In Wordlist!
                                        </Badge>
                                    )}
                                    {wordlistResult === 'safe' && (
                                        <Badge className="bg-green-500/10 text-green-400 border-green-500/20 text-[10px] gap-1">
                                            <CheckCircle className="h-3 w-3" /> Not Found
                                        </Badge>
                                    )}

                                    {/* Crack hash button (driven by server-side classification — no reveal needed to surface the affordance). */}
                                    {item.password_looks_like_hash && crackResult.status === 'idle' && (
                                        <Button
                                            variant="outline" size="sm"
                                            className="h-6 text-[10px] px-2 border-amber-700/50 bg-amber-900/20 hover:bg-amber-900/30 text-amber-400"
                                            onClick={handleCrackHash}
                                        >
                                            <Hash className="h-3 w-3 mr-1" />
                                            Crack Hash
                                        </Button>
                                    )}
                                    {crackResult.status === 'cracking' && (
                                        <Badge className="bg-slate-800 text-slate-400 border-slate-700 text-[10px] gap-1">
                                            <Spinner size="xs" /> Cracking…
                                        </Badge>
                                    )}
                                    {crackResult.status === 'cracked' && (
                                        <div className="flex items-center gap-1.5">
                                            <Badge className="bg-emerald-500/10 text-emerald-400 border-emerald-500/20 text-[10px] gap-1">
                                                <CheckCircle className="h-3 w-3" /> {crackResult.hashType?.toUpperCase()}
                                            </Badge>
                                            <span className="text-xs text-emerald-400 font-mono font-bold">{crackResult.password}</span>
                                            <Button aria-label="Copy"
                                                variant="ghost" size="icon" className="h-4 w-4 text-emerald-400 p-0"
                                                onClick={() => copyToClipboard(crackResult.password!, `${item.id}-cracked`)}
                                                {...track('vault.copy')}
                                            >
                                                {copiedId === `${item.id}-cracked` ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                                            </Button>
                                        </div>
                                    )}
                                    {crackResult.status === 'not_found' && (
                                        <Badge className="bg-slate-800 text-slate-500 border-slate-700 text-[10px] gap-1" title={crackResult.note}>
                                            <XCircle className="h-3 w-3" /> No Match
                                        </Badge>
                                    )}
                                </div>
                            )}
                        </>
                    )}

                    {item.item_type === 'FILE' && (
                        <div className="flex flex-col gap-2">
                            <div className="flex items-center justify-between">
                                <span className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Filename</span>
                                <span className="text-xs text-white truncate max-w-[120px]">{item.filename}</span>
                            </div>
                            <Button
                                variant="outline" size="sm"
                                className="w-full text-xs border-slate-700 bg-slate-800 hover:bg-slate-700 text-slate-300 h-8"
                                onClick={() => {
                                    handleSecureDownload(item.id, item.filename || 'file');
                                }}
                            >
                                <Download className="h-3 w-3 mr-2" />
                                Download Securely
                            </Button>
                        </div>
                    )}

                    {(item.item_type === 'NOTE' || item.item_type === 'KEY') && (
                        <div className="flex flex-col gap-2">
                            <div className="flex items-center justify-between">
                                <span className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Content</span>
                                <div className="flex items-center gap-1">
                                    <Button aria-label="Show or hide"
                                        variant="ghost" size="icon" className="h-5 w-5 text-slate-500 p-0"
                                        onClick={() => togglePassword(item.id)}
                                        disabled={!item.has_note}
                                        {...(isRevealed ? {} : track('vault.reveal'))}
                                    >
                                        {isRevealed ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
                                    </Button>
                                    {item.has_note && (
                                        <Button aria-label="Copy"
                                            variant="ghost" size="icon" className="h-5 w-5 text-slate-500 p-0"
                                            onClick={() => handleCopyField('note', item.id)}
                                            {...track('vault.copy')}
                                        >
                                            {copiedId === item.id ? <Check className="h-3 w-3 text-emerald-500" /> : <Copy className="h-3 w-3" />}
                                        </Button>
                                    )}
                                </div>
                            </div>
                            <div className="bg-slate-900/80 rounded-lg p-2 max-h-24 overflow-y-auto">
                                <p className="text-[10px] font-mono whitespace-pre-wrap text-slate-300">
                                    {isRevealed ? (revealed?.note || 'No content') : (item.has_note ? '••••••••' : 'No content')}
                                </p>
                            </div>
                        </div>
                    )}
                </div>

                {/* Linked items footer */}
                {((item.findings && item.findings.length > 0) || (item.testcases && item.testcases.length > 0) || (item.assets && item.assets.length > 0) || noteCount > 0) && (
                    <div className="flex items-center gap-3 pt-2 border-t border-slate-800/50 mt-2">
                        <LinkTooltip
                            icon={<Bug className="h-3 w-3" />}
                            count={item.findings?.length || 0}
                            items={(item.findings || []).map((f) => ({ name: f.title, href: `/findings/${f.id}?engagementId=${engagementId}&tab=vault` }))}
                            label="Findings"
                            colorClass="text-red-400"
                            countClass="text-[10px] font-bold"
                        />
                        <LinkTooltip
                            icon={<CheckSquare className="h-3 w-3" />}
                            count={item.testcases?.length || 0}
                            items={(item.testcases || []).map((t) => ({ name: t.title, href: `/testcases/${t.id}?engagementId=${engagementId}&tab=vault` }))}
                            label="Test Cases"
                            colorClass="text-emerald-400"
                            countClass="text-[10px] font-bold"
                        />
                        <LinkTooltip
                            icon={<Server className="h-3 w-3" />}
                            count={item.assets?.length || 0}
                            items={(item.assets || []).map((a) => ({ name: a.name || a.identifier || '', href: `/assets/${a.id}?engagementId=${engagementId}&tab=vault` }))}
                            label="Assets"
                            colorClass="text-blue-400"
                            countClass="text-[10px] font-bold"
                        />
                        <LinkTooltip
                            icon={<StickyNote className="h-3 w-3" />}
                            count={noteCount}
                            items={[]}
                            label="Notes"
                            colorClass="text-teal-400"
                            countClass="text-[10px] font-bold"
                        />
                    </div>
                )}
            </CardContent>
        </Card>
    );
};

// ── Vault Item Row (Table view) ──
const VaultItemRow = ({
    item, engagementId, getItemIcon, handleDeleteItem, togglePassword,
    copyToClipboard, revealedItems, revealAndGet, copiedId, handleSecureDownload, onEdit, onLink, engagementName,
}: VaultItemViewProps) => {
    const canDeleteVault = useCanDelete(engagementId, 'vault', item.created_by);
    const canEditVault = useCanEdit(engagementId, 'vault', item.created_by);
    const [chainOpen, setChainOpen] = useState(false);
    const noteCount = item._noteCount || 0;
    // GHSA-fp69-w2mg-4pqp: see VaultItemCard for the parallel rationale.
    const revealed = revealedItems[item.id];
    const isRevealed = !!revealed;
    const handleCopyField = async (field: 'username' | 'password' | 'note', copiedKey: string) => {
        const data = revealed || (await revealAndGet(item.id));
        const value = data?.[field];
        if (value) copyToClipboard(value, copiedKey);
    };

    // Wordlist check / hash crack — same affordances as the card view, surfaced
    // here as row actions with toast results so table mode keeps them.
    const checkPassword = useCheckPassword();
    const lookupHash = useLookupHash();
    const [checking, setChecking] = useState(false);
    const [cracking, setCracking] = useState(false);
    const handleCheckWordlist = async () => {
        if (!item.has_password || checking) return;
        setChecking(true);
        try {
            const data = revealed || (await revealAndGet(item.id));
            if (!data?.password) { toast.error('Nothing to check'); return; }
            const res = await checkPassword.mutateAsync(data.password);
            if (res.found) toast.warning('Password found in wordlist', { description: 'This credential appears in a known wordlist.' });
            else toast.success('Not found in the wordlist');
        } catch { toast.error('Wordlist check failed'); }
        finally { setChecking(false); }
    };
    const handleCrackHash = async () => {
        if (!item.has_password || cracking) return;
        setCracking(true);
        try {
            const data = revealed || (await revealAndGet(item.id));
            if (!data?.password) { toast.error('Nothing to crack'); return; }
            const res = await lookupHash.mutateAsync(data.password);
            if (res.found) {
                copyToClipboard(res.password ?? '', `${item.id}-cracked`);
                toast.success(`Cracked${res.hash_type ? ` (${res.hash_type.toUpperCase()})` : ''}: ${res.password}`, { description: 'Copied to clipboard.' });
            } else {
                toast.info('Hash not cracked', { description: res.note || 'No match in the available wordlists.' });
            }
        } catch { toast.error('Hash crack failed'); }
        finally { setCracking(false); }
    };

    return (
        <div className="group flex items-center gap-3 px-4 py-2.5 bg-slate-900/40 hover:bg-slate-900/70 border border-slate-800 rounded-xl transition-colors">
            {/* Icon + Name */}
            <div className="flex items-center gap-2 w-48 min-w-0 flex-shrink-0">
                <div className="p-1 rounded-md bg-slate-800 border border-slate-700 flex-shrink-0">
                    {getItemIcon(item.item_type)}
                </div>
                <span className="text-xs font-semibold text-white truncate">{item.name}</span>
            </div>
            {/* Type badge */}
            <div className="w-24 flex-shrink-0">
                <Badge variant="outline" className="text-[9px] border-slate-700 text-slate-400 uppercase tracking-wider">{item.item_type}</Badge>
            </div>
            {/* Username / content preview - equal flex share with password */}
            <div className="flex-[2] min-w-0 text-xs text-slate-400 truncate">
                {item.item_type === 'CREDENTIAL' && (isRevealed ? (revealed?.username || '—') : (item.has_username ? '•••' : '—'))}
                {item.item_type === 'FILE' && (item.filename || '—')}
                {(item.item_type === 'NOTE' || item.item_type === 'KEY') && (
                    <span className="font-mono text-[10px]">
                        {isRevealed
                            ? ((revealed?.note || '').slice(0, 40) + ((revealed?.note || '').length > 40 ? '…' : ''))
                            : (item.has_note ? '••••••••' : '')}
                    </span>
                )}
            </div>
            {/* Password field - equal flex share with content */}
            {item.item_type === 'CREDENTIAL' ? (
                <div className="flex items-center gap-1 flex-[2] min-w-0">
                    <span className="text-xs font-mono text-primary truncate max-w-[90px]">
                        {isRevealed ? (revealed?.password || '—') : (item.has_password ? '••••••••' : '—')}
                    </span>
                    <Button aria-label="Show or hide" variant="ghost" size="icon" className="h-5 w-5 text-slate-500 p-0 flex-shrink-0" onClick={() => togglePassword(item.id)} {...(isRevealed ? {} : track('vault.reveal'))}>
                        {isRevealed ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
                    </Button>
                    {item.has_password && (
                        <Button aria-label="Copy" variant="ghost" size="icon" className="h-5 w-5 text-slate-500 p-0 flex-shrink-0" onClick={() => handleCopyField('password', `${item.id}-pwd`)} {...track('vault.copy')}>
                            {copiedId === `${item.id}-pwd` ? <Check className="h-3 w-3 text-emerald-500" /> : <Copy className="h-3 w-3" />}
                        </Button>
                    )}
                </div>
            ) : <div className="flex-[2] min-w-0" />}
            {/* Links - icon + count, hover for names */}
            <div className="flex items-center gap-2.5 w-32 flex-shrink-0">
                <LinkTooltip
                    icon={<Bug className="h-3 w-3" />}
                    count={item.findings?.length || 0}
                    items={(item.findings || []).map((f) => ({ name: f.title, href: `/findings/${f.id}?engagementId=${engagementId}&tab=vault` }))}
                    label="Findings"
                    colorClass="text-red-400"
                    countClass="text-[10px] font-bold"
                />
                <LinkTooltip
                    icon={<CheckSquare className="h-3 w-3" />}
                    count={item.testcases?.length || 0}
                    items={(item.testcases || []).map((t) => ({ name: t.title, href: `/testcases/${t.id}?engagementId=${engagementId}&tab=vault` }))}
                    label="Test Cases"
                    colorClass="text-emerald-400"
                    countClass="text-[10px] font-bold"
                />
                <LinkTooltip
                    icon={<Server className="h-3 w-3" />}
                    count={item.assets?.length || 0}
                    items={(item.assets || []).map((a) => ({ name: a.name || a.identifier || '', href: `/assets/${a.id}?engagementId=${engagementId}&tab=vault` }))}
                    label="Assets"
                    colorClass="text-blue-400"
                    countClass="text-[10px] font-bold"
                />
                <LinkTooltip
                    icon={<StickyNote className="h-3 w-3" />}
                    count={noteCount}
                    items={[]}
                    label="Notes"
                    colorClass="text-teal-400"
                    countClass="text-[10px] font-bold"
                />
            </div>
            {/* Creator avatar (hover for username) */}
            <div className="w-6 flex-shrink-0">
                <TooltipProvider delayDuration={200}>
                    <Tooltip>
                        <TooltipTrigger asChild>
                            <span className="inline-block">
                                <UserAvatar
                                    user={{
                                        id: item.created_by,
                                        username: item.created_by_username || 'System',
                                        profile_photo: item.created_by_profile_photo,
                                    }}
                                    className="h-5 w-5 text-[8px]"
                                />
                            </span>
                        </TooltipTrigger>
                        <TooltipContent side="top">
                            <span className="text-xs">{item.created_by_username || 'System'}</span>
                        </TooltipContent>
                    </Tooltip>
                </TooltipProvider>
            </div>
            {/* Date + time */}
            <div className="w-40 flex-shrink-0 text-[10px] text-slate-500">
                {formatDateTime(parseUTCDate(item.created_at))}
            </div>
            {/* Actions */}
            <div className="flex-shrink-0">
                <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                        <Button aria-label="More actions" variant="ghost" size="icon" className="h-7 w-7 text-slate-500 hover:text-white">
                            <MoreVertical className="h-3.5 w-3.5" />
                        </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent className="bg-slate-900 border-slate-800 text-white">
                        {canEditVault && (
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={() => afterMenuClose(() => onEdit(item))}>
                                <Plus className="h-4 w-4 mr-2" /> Edit Details
                            </DropdownMenuItem>
                        )}
                        <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={() => afterMenuClose(() => onLink(item))}>
                            <Link2 className="h-4 w-4 mr-2" /> Link Resources
                        </DropdownMenuItem>
                        <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={() => afterMenuClose(() => setChainOpen(true))}>
                            <GitBranch className="h-4 w-4 mr-2" /> Attack Chain
                        </DropdownMenuItem>
                        <PinMenuItem kind="vault_item" id={item.id} label={item.name} engagementId={engagementId} engagementName={engagementName}
                            className="text-slate-300 focus:bg-slate-800/50 focus:text-white" />
                        {item.item_type === 'CREDENTIAL' && item.has_password && (
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={handleCheckWordlist} disabled={checking}>
                                {checking ? <Spinner className="mr-2" /> : <Search className="h-4 w-4 mr-2" />} Check Wordlist
                            </DropdownMenuItem>
                        )}
                        {item.password_looks_like_hash && (
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={handleCrackHash} disabled={cracking}>
                                {cracking ? <Spinner className="mr-2" /> : <Zap className="h-4 w-4 mr-2" />} Crack Hash
                            </DropdownMenuItem>
                        )}
                        {item.item_type === 'FILE' && (
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800" onClick={() => handleSecureDownload(item.id, item.filename || 'file')}>
                                <Download className="h-4 w-4 mr-2" /> Download
                            </DropdownMenuItem>
                        )}
                        {canDeleteVault && (
                            <DropdownMenuItem className="text-red-400 focus:bg-red-500/10 focus:text-red-400" onClick={() => afterMenuClose(() => handleDeleteItem(item.id))}>
                                <Trash2 className="h-4 w-4 mr-2" /> Delete
                            </DropdownMenuItem>
                        )}
                    </DropdownMenuContent>
                </DropdownMenu>
                <ChainLinksDialog open={chainOpen} onOpenChange={setChainOpen} engagementId={engagementId} entityType="vault_item" entityId={item.id} entityName={item.name} canEdit={canEditVault} />
            </div>
        </div>
    );
};

/** URL keys of the vault list (prefixed v_ on the engagement page). */
const VAULT_SPEC = {
    q: { kind: 'string' },
    type: { kind: 'enum', values: ['ALL', 'CREDENTIAL', 'KEY', 'FILE', 'NOTE'], default: 'ALL' },
    sort: { kind: 'enum', values: ['date', 'name', 'type'], default: 'date' },
    page: { kind: 'int', default: 1, min: 1 },
    size: { kind: 'int', default: 50, min: 1, max: 500 },
} satisfies ParamSpec;

const VAULT_SORT = {
    date: { sort_by: 'created_at', sort_order: 'desc' },
    name: { sort_by: 'name', sort_order: 'asc' },
    type: { sort_by: 'item_type', sort_order: 'asc' },
} as const;

export function VaultTab({ engagementId }: VaultTabProps) {
    const uploadLimits = useUploadLimits();
    // View state lives in the URL (v_-prefixed: the engagement page hosts
    // several lists).
    const [vp, setVp] = useListParams(VAULT_SPEC, 'v_');
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.vault.max, page: vp.page, size: vp.size, setPage: (n) => setVp({ page: n }), setSize: (n) => setVp({ size: n }), resetKey: vp });
    const [searchQuery, setSearchQuery] = useState(vp.q);
    const debouncedVaultSearch = useDebounce(searchQuery, 300);
    useEffect(() => { if (debouncedVaultSearch !== vp.q) setVp({ q: debouncedVaultSearch }); }, [debouncedVaultSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearchQuery(vp.q); }, [vp.q]);
    const sortBy = vp.sort as 'name' | 'date' | 'type';
    const setSortBy = (v: 'name' | 'date' | 'type') => setVp({ sort: v });
    const filterType = vp.type as 'ALL' | 'CREDENTIAL' | 'KEY' | 'FILE' | 'NOTE';
    const setFilterType = (v: typeof filterType) => setVp({ type: v });
    const { data: vaultPage, isLoading, isFetching: vaultFetching, isError: loadFailed, error: loadError, refetch: refetchList } = useVaultItemsPage({
        engagement_id: engagementId,
        q: vp.q || undefined,
        item_type: filterType === 'ALL' ? undefined : [filterType],
        ...VAULT_SORT[sortBy],
        ...paging.request,
    });
    const items = useMemo(() => vaultPage?.rows ?? [], [vaultPage]);
    const vaultTotal = vaultPage?.total ?? 0;
    // The skeleton draws the items that will arrive: the tab badge's count.
    const { data: counts } = useEngagementCounts(engagementId);
    const expected = useExpectedRows(null, {
        known: counts?.vault, skip: paging.request.skip, cap: paging.request.limit, fallback: 6,
    });
    const { data: vaultFacets } = useVaultFacets(engagementId);
    const createItem = useCreateVaultItem(engagementId);
    const updateItem = useUpdateVaultItem(engagementId);
    const deleteItem = useDeleteVaultItem(engagementId);
    const { data: noteLinks } = useEngagementNoteLinks(engagementId);

    // Note count per vault item
    const noteCountByVaultItem = useMemo(() => {
        const map: Record<string, number> = {};
        Object.entries((noteLinks?.vault_item ?? {})).forEach(([vid, arr]) => { map[vid] = arr.length; });
        return map;
    }, [noteLinks]);
    const linkToFinding = useLinkVaultToFinding();
    const unlinkFromFinding = useUnlinkVaultFromFinding();
    const linkToTestCase = useLinkVaultToTestCase();
    const unlinkFromTestCase = useUnlinkVaultFromTestCase();
    const linkToAsset = useLinkVaultToAsset();
    const unlinkFromAsset = useUnlinkVaultFromAsset();

    // Permission guards
    const canCreateVault = usePermission(engagementId, 'vault_create');
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // View preferences
    const [viewMode, setViewMode] = useState<'tile' | 'table'>(() =>
        readPref('redwire_vault_view_mode') as 'tile' | 'table' || 'tile'
    );
    const setView = (mode: 'tile' | 'table') => {
        setViewMode(mode);
        writePref('redwire_vault_view_mode', mode);
    };

    // Sort + filter state

    // Link dialog state — uses the shared LinkEntityDialog
    const [isLinkDialogOpen, setIsLinkDialogOpen] = useState(false);
    const [linkingItem, setLinkingItem] = useState<VaultItem | null>(null);

    const handleOpenLinkDialog = (item: VaultItem) => {
        setLinkingItem(item);
        setIsLinkDialogOpen(true);
    };

    const handleEntityLink = async (type: LinkResourceType, resourceId: string) => {
        if (!linkingItem) return;
        const args = { vaultItemId: linkingItem.id };
        if (type === 'findings') await linkToFinding.mutateAsync({ ...args, findingId: resourceId });
        if (type === 'testcases') await linkToTestCase.mutateAsync({ ...args, testcaseId: resourceId });
        if (type === 'assets') await linkToAsset.mutateAsync({ ...args, assetId: resourceId });
    };
    const handleEntityUnlink = async (type: LinkResourceType, resourceId: string) => {
        if (!linkingItem) return;
        const args = { vaultItemId: linkingItem.id };
        if (type === 'findings') await unlinkFromFinding.mutateAsync({ ...args, findingId: resourceId });
        if (type === 'testcases') await unlinkFromTestCase.mutateAsync({ ...args, testcaseId: resourceId });
        if (type === 'assets') await unlinkFromAsset.mutateAsync({ ...args, assetId: resourceId });
    };

    const linkingItemLinkedIds: LinkedIdMap = {
        findings: new Set((linkingItem?.findings ?? []).map((f) => f.id)),
        testcases: new Set((linkingItem?.testcases ?? []).map((t) => t.id)),
        assets: new Set((linkingItem?.assets ?? []).map((a) => a.id)),
        vault_items: new Set(),
        cleanup_artifacts: new Set(),
        intel: new Set(),
        infra: new Set(),
    };



    const [isAddDialogOpen, setIsAddDialogOpen] = useState(false);
    // A dashboard quick action links here with ?create=1.
    useCreateParam(canCreateVault, () => setIsAddDialogOpen(true));
    const [newItem, setNewItem] = useState<{
        name: string;
        item_type: 'CREDENTIAL' | 'KEY' | 'FILE' | 'NOTE';
        username: string;
        password: string;
        note: string;
        description: string;
    }>({
        name: '',
        item_type: 'CREDENTIAL',
        username: '',
        password: '',
        note: '',
        description: ''
    });
    const [selectedFile, setSelectedFile] = useState<File | null>(null);
    const [isSubmitting, setIsSubmitting] = useState(false);
    // GHSA-fp69-w2mg-4pqp follow-up: the list response carries metadata
    // only. ``revealedItems`` stores the decrypted plaintext for items
    // the user has explicitly toggled open via the eye-icon. Presence in
    // the map means "revealed"; absence means "masked". The server
    // dedups the audit log per (user, item) over 5 minutes so multiple
    // toggles in quick succession don't multiply the log rows.
    const [revealedItems, setRevealedItems] = useState<Record<string, VaultItemReveal | undefined>>({});
    const forgetRevealed = (id: string) => setRevealedItems(prev => {
        if (!(id in prev)) return prev;
        const next = { ...prev };
        delete next[id];
        return next;
    });
    const [copiedId, setCopiedId] = useState<string | null>(null);

    const [isEditDialogOpen, setIsEditDialogOpen] = useState(false);
    const [editingItem, setEditingItem] = useState<VaultItem | null>(null);
    const [editForm, setEditForm] = useState({
        name: '',
        username: '',
        password: '',
        note: '',
        description: ''
    });

    // Someone else edited (or deleted) an item whose plaintext we hold:
    // drop the cached copy once the refreshed list shows a newer version,
    // so it's re-fetched on next use instead of serving the old secret.
    useEffect(() => {
        const current = new Map(items.map(i => [i.id, i.updated_at]));
        setRevealedItems(prev => {
            let changed = false;
            const next = { ...prev };
            for (const [id, rev] of Object.entries(prev)) {
                if (!rev) continue;
                if (!current.has(id) || (rev.updated_at && current.get(id) !== rev.updated_at)) {
                    delete next[id];
                    changed = true;
                }
            }
            return changed ? next : prev;
        });
    }, [items]);

    const handleEditItem = async (item: VaultItem) => {
        // Need plaintext to seed the edit form so the user sees the
        // current values. Reveal triggers an audit row (deduped per
        // 5min) — editing a credential is itself an access event.
        const revealed = await revealAndGet(item.id);
        if (!revealed) return;
        setEditingItem(item);
        setEditForm({
            name: revealed.name || '',
            username: revealed.username || '',
            password: revealed.password || '',
            note: revealed.note || '',
            description: revealed.description || ''
        });
        setIsEditDialogOpen(true);
    };

    const handleUpdateItem = async () => {
        if (!editingItem) return;
        setIsSubmitting(true);
        try {
            await updateItem.mutateAsync({ id: editingItem.id, ...editForm });
            // The cached plaintext is now stale: without this, reveal, copy
            // and the next edit would keep using the old secret.
            forgetRevealed(editingItem.id);
            toast.success('Vault item updated');
            setIsEditDialogOpen(false);
            setEditingItem(null);
        } catch (error) {
            const detail = apiErrorMessage(error);
            console.error('Failed to update vault item:', detail, error);
            toast.error(`Failed to update: ${detail}`);
        } finally {
            setIsSubmitting(false);
        }
    };

    const handleAddItem = async () => {
        // Validate required fields
        if (!newItem.name.trim()) {
            toast.error('Item name is required');
            return;
        }
        if (newItem.item_type === 'CREDENTIAL' && !newItem.username.trim() && !newItem.password.trim()) {
            toast.error('At least a username or password is required for credentials');
            return;
        }
        if (newItem.item_type === 'KEY' && !newItem.note.trim()) {
            toast.error('Key content is required');
            return;
        }
        if (newItem.item_type === 'NOTE' && !newItem.note.trim()) {
            toast.error('Note content is required');
            return;
        }
        if (newItem.item_type === 'FILE' && !selectedFile) {
            toast.error('Please select a file to upload');
            return;
        }

        setIsSubmitting(true);
        try {
            await createItem.mutateAsync({ item: newItem, file: selectedFile });
            toast.success('Vault item created');
            setNewItem({
                name: '',
                item_type: 'CREDENTIAL',
                username: '',
                password: '',
                note: '',
                description: ''
            });
            setSelectedFile(null);
            setIsAddDialogOpen(false);
        } catch (error) {
            console.error('Failed to add vault item:', error);
            toast.error(getErrorMessage(error, 'Failed to add item to vault'));
        } finally {
            setIsSubmitting(false);
        }
    };

    const handleDeleteItem = async (id: string) => {
        const confirmed = await confirm({
            title: 'Delete Vault Item',
            description: 'Are you sure you want to delete this vault item? This cannot be undone.',
        });
        if (!confirmed) return;

        try {
            await deleteItem.mutateAsync(id);
            toast.success('Vault item deleted');
        } catch (error) {
            console.error('Failed to delete vault item:', error);
            toast.error(getErrorMessage(error, 'Failed to delete vault item'));
        }
    };

    // Fetch & cache the decrypted plaintext for an item. Used by the
    // eye-icon toggle, copy-to-clipboard, wordlist/hash actions, and
    // the edit dialog opener — every path that needs ciphertext-back.
    const revealAndGet = async (id: string): Promise<VaultItemReveal | null> => {
        if (revealedItems[id]) return revealedItems[id]!;
        try {
            const data = await revealVaultItem(id);
            setRevealedItems(prev => ({ ...prev, [id]: data }));
            return data;
        } catch (e) {
            console.error('Failed to reveal vault item:', e);
            toast.error('Failed to reveal credential');
            return null;
        }
    };

    const togglePassword = async (id: string) => {
        if (revealedItems[id]) {
            // Mask: clear the cached plaintext. A subsequent unmask will
            // re-fetch — but the server dedups within 5 min so it
            // won't log a fresh row unless that window has elapsed.
            setRevealedItems(prev => {
                const next = { ...prev };
                delete next[id];
                return next;
            });
        } else {
            await revealAndGet(id);
        }
    };

    const handleSecureDownload = async (itemId: string, filename: string) => {
        try {
            const blob = await downloadVaultFile(itemId);
            // Save only — never render. An octet-stream blob can't be sniffed
            // into HTML/SVG on the app's origin (the old extra window.open of
            // this URL could run a stored file's script), and the URL is
            // revoked once the click has started the download.
            downloadBlob(new Blob([blob], { type: 'application/octet-stream' }), filename);
        } catch (error) {
            console.error('Download failed:', error);
            toast.error('Failed to download file securely');
        }
    };

    const copyToClipboard = async (text: string, id: string) => {
        if (!(await copyText(text))) return;
        setCopiedId(id);
        setTimeout(() => setCopiedId(null), 2000);
    };

    // Filtered, searched and sorted on the server.
    const processedItems = items;

    const getItemIcon = (type: string) => {
        switch (type) {
            case 'CREDENTIAL': return <Lock className="h-4 w-4 text-amber-400" />;
            case 'KEY': return <Key className="h-4 w-4 text-primary" />;
            case 'FILE': return <FileKey className="h-4 w-4 text-blue-400" />;
            case 'NOTE': return <Shield className="h-4 w-4 text-emerald-400" />;
            default: return <Lock className="h-4 w-4 text-slate-400" />;
        }
    };

    // Sub-tab state (Secrets vs Spray Tracker)
    const [subTab, setSubTab] = useState<'secrets' | 'spray'>('secrets');

    // ?vaultItemId=: one item opened from a link (a sidebar pin or recent),
    // shown above the list whatever page / filter the list is on.
    const searchParams = useSearchParams();
    const router = useRouter();
    const pathname = usePathname();
    const focusId = searchParams?.get('vaultItemId') || null;
    const { data: engagement } = useEngagement(engagementId);
    const { data: focusFetched, isError: focusFailed } = useVaultItem(engagementId, focusId);
    const focusItem = focusFetched && focusFetched.engagement_id === engagementId ? focusFetched : undefined;
    useRecordVisit('vault_item', focusItem?.id, focusItem?.name, { engagementId, engagementName: engagement?.name });
    useEffect(() => { if (focusId) setSubTab('secrets'); }, [focusId]);
    const closeFocus = () => {
        const p = new URLSearchParams(searchParams?.toString() || '');
        p.delete('vaultItemId');
        router.replace(`${pathname}?${p.toString()}`, { scroll: false });
    };

    return (
        <>
            {/* Sub-tab switcher (shared sub-tab look; content renders below) */}
            <Tabs value={subTab} onValueChange={(v) => setSubTab(v as 'secrets' | 'spray')} className="mb-4">
                <SubTabsList>
                    <SubTabsTrigger value="secrets" tone="amber" icon={Lock}>Secrets</SubTabsTrigger>
                    <SubTabsTrigger value="spray" tone="amber" icon={Target}>Spray Tracker</SubTabsTrigger>
                </SubTabsList>
            </Tabs>

            {subTab === 'spray' ? (
                <SprayTracker engagementId={engagementId} />
            ) : (
            <>
            <div className="space-y-6">
                {/* Toolbar */}
                <div className="flex flex-col gap-3">
                    {/* Row 1: search + sort + view toggle */}
                    <div className="flex flex-col md:flex-row md:items-center gap-3">
                        <div className="relative flex-1 max-w-md">
                            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                            <Input
                                placeholder="Search vault items…"
                                className="pl-10 bg-slate-900/50 border-slate-800 text-white h-10 w-full rounded-xl focus:ring-primary/20"
                                value={searchQuery}
                                onChange={(e) => setSearchQuery(e.target.value)}
                            />
                        </div>
                        <ResultCount count={vaultTotal} total={vaultFacets?.total} noun="item" />
                        <div className="flex items-center gap-2">
                            {/* Sort */}
                            <Select value={sortBy} onValueChange={(v) => setSortBy(v as typeof sortBy)}>
                                <SelectTrigger className="h-9 w-36 bg-slate-900/50 border-slate-800 text-slate-300 text-xs rounded-lg">
                                    <ArrowUpDown className="h-3 w-3 mr-1.5 text-slate-500" />
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                    <SelectItem value="date">Newest first</SelectItem>
                                    <SelectItem value="name">Name A–Z</SelectItem>
                                    <SelectItem value="type">By type</SelectItem>
                                </SelectContent>
                            </Select>
                            {/* View toggle */}
                            <div className="flex items-center bg-slate-900/50 border border-slate-800 rounded-lg p-1">
                                <button aria-label="Tile view"
                                    className={`px-2.5 py-1.5 rounded-md transition-colors ${
                                        viewMode === 'tile' ? 'bg-primary/15 text-primary' : 'text-slate-400 hover:text-white hover:bg-slate-800/50'
                                    }`}
                                    onClick={() => setView('tile')}
                                    title="Tile view"
                                >
                                    <LayoutGrid className="h-4 w-4" />
                                </button>
                                <button aria-label="Table view"
                                    className={`px-2.5 py-1.5 rounded-md transition-colors ${
                                        viewMode === 'table' ? 'bg-primary/15 text-primary' : 'text-slate-400 hover:text-white hover:bg-slate-800/50'
                                    }`}
                                    onClick={() => setView('table')}
                                    title="Table view"
                                >
                                    <List className="h-4 w-4" />
                                </button>
                            </div>
                        </div>
                        {/* Add button - far right */}
                        {canCreateVault && (
                            <Button
                                className="bg-primary hover:bg-primary/90 text-white rounded-xl shadow-lg shadow-primary/20 ml-auto flex-shrink-0"
                                onClick={() => setIsAddDialogOpen(true)}
                                {...track('vault.create')}
                            >
                                <Plus className="h-4 w-4 mr-2" />
                                Add Secret Item
                            </Button>
                        )}
                    </div>
                    {/* Row 2: type filter chips */}
                    <div className="flex items-center gap-1.5 flex-wrap">
                        {(['ALL', 'CREDENTIAL', 'KEY', 'FILE', 'NOTE'] as const).map(type => (
                            <button
                                key={type}
                                onClick={() => setFilterType(type)}
                                className={`px-3 py-1 rounded-full text-[11px] font-semibold border transition-colors ${
                                    filterType === type
                                        ? 'bg-primary/15 border-primary/40 text-primary'
                                        : 'bg-slate-900/50 border-slate-700 text-slate-400 hover:border-slate-500 hover:text-white'
                                }`}
                            >
                                {type === 'ALL' ? 'All' : type === 'CREDENTIAL' ? 'Credentials' : type === 'KEY' ? 'Keys' : type === 'FILE' ? 'Files' : 'Notes'}
                                {type !== 'ALL' && (
                                    <span className="ml-1.5 opacity-60">
                                        {vaultFacets?.types[type] ?? 0}
                                    </span>
                                )}
                                {type === 'ALL' && <span className="ml-1.5 opacity-60">{vaultFacets?.total ?? 0}</span>}
                            </button>
                        ))}
                    </div>
                </div>

                {/* Add Item Dialog */}
                <Dialog open={isAddDialogOpen} onOpenChange={setIsAddDialogOpen}>
                    <DialogContent onKeyDown={submitOnEnter(handleAddItem, isSubmitting || !newItem.name.trim())} className="bg-slate-900 border-slate-800 text-white sm:max-w-[500px]">
                        <DialogHeader>
                            <DialogTitle>Add Vault Item</DialogTitle>
                            <DialogDescription className="text-slate-400">
                                Securely store credentials, keys, or sensitive notes.
                            </DialogDescription>
                        </DialogHeader>

                        <div className="space-y-4 py-4">
                            <div className="grid grid-cols-2 gap-4">
                                <div className="space-y-2">
                                    <Label>Item Name *</Label>
                                    <Input
                                        value={newItem.name}
                                        onChange={(e) => setNewItem({ ...newItem, name: e.target.value })}
                                        placeholder="e.g. Domain Admin"
                                        className={`bg-slate-950/50 border-slate-800 ${!newItem.name.trim() ? 'border-red-500/50 focus:ring-red-500/20' : ''}`}
                                        required
                                    />
                                    {!newItem.name.trim() && (
                                        <p className="text-xs text-red-400">Required</p>
                                    )}
                                </div>
                                <div className="space-y-2">
                                    <Label>Type</Label>
                                    <Select
                                        value={newItem.item_type}
                                        onValueChange={(v) => setNewItem({ ...newItem, item_type: v as VaultItem['item_type'] })}
                                    >
                                        <SelectTrigger className="bg-slate-950/50 border-slate-800">
                                            <SelectValue />
                                        </SelectTrigger>
                                        <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                            <SelectItem value="CREDENTIAL">Credential</SelectItem>
                                            <SelectItem value="KEY">Encryption Key</SelectItem>
                                            <SelectItem value="FILE">Sensitive File</SelectItem>
                                            <SelectItem value="NOTE">Secure Note</SelectItem>
                                        </SelectContent>
                                    </Select>
                                </div>
                            </div>

                            {newItem.item_type === 'CREDENTIAL' && (
                                <div className="grid grid-cols-2 gap-4">
                                    <div className="space-y-2">
                                        <Label>Username</Label>
                                        <Input
                                            value={newItem.username}
                                            onChange={(e) => setNewItem({ ...newItem, username: e.target.value })}
                                            className="bg-slate-950/50 border-slate-800"
                                        />
                                    </div>
                                    <div className="space-y-2">
                                        <Label>Password</Label>
                                        <Input
                                            type="password"
                                            value={newItem.password}
                                            onChange={(e) => setNewItem({ ...newItem, password: e.target.value })}
                                            className="bg-slate-950/50 border-slate-800"
                                        />
                                    </div>
                                </div>
                            )}

                            {newItem.item_type === 'KEY' && (
                                <div className="space-y-2">
                                    <Label>Private/Public Key</Label>
                                    <Textarea
                                        value={newItem.note}
                                        onChange={(e) => setNewItem({ ...newItem, note: e.target.value })}
                                        className="bg-slate-950/50 border-slate-800 font-mono text-xs h-32"
                                        placeholder="-----BEGIN RSA PRIVATE KEY-----"
                                    />
                                </div>
                            )}

                            {newItem.item_type === 'FILE' && (
                                <div className="space-y-2">
                                    <Label>Choose File</Label>
                                    {!selectedFile ? (
                                        <FileDropzone
                                            onFiles={(files) => setSelectedFile(files[0])}
                                            maxSizeBytes={uploadLimits.vault_file}
                                            disabled={isSubmitting}
                                            compact
                                            hint="Keys, certs, configs, or any secret file"
                                        />
                                    ) : (
                                        <SelectedFileCard
                                            file={selectedFile}
                                            onRemove={() => setSelectedFile(null)}
                                            disabled={isSubmitting}
                                        />
                                    )}
                                </div>
                            )}

                            {newItem.item_type === 'NOTE' && (
                                <div className="space-y-2">
                                    <Label>Secure Note</Label>
                                    <Textarea
                                        value={newItem.note}
                                        onChange={(e) => setNewItem({ ...newItem, note: e.target.value })}
                                        className="bg-slate-950/50 border-slate-800 h-32"
                                    />
                                </div>
                            )}

                            <div className="space-y-2">
                                <Label>Description (Public)</Label>
                                <Input
                                    value={newItem.description}
                                    onChange={(e) => setNewItem({ ...newItem, description: e.target.value })}
                                    placeholder="Brief context for the team"
                                    className="bg-slate-950/50 border-slate-800"
                                />
                            </div>
                        </div>

                        <DialogFooter>
                            <Button variant="ghost" onClick={() => setIsAddDialogOpen(false)} disabled={isSubmitting}>
                                Cancel
                            </Button>
                            <Button type="submit"
                                className="bg-primary hover:bg-primary/90"
                                onClick={handleAddItem}
                                disabled={isSubmitting || !newItem.name.trim()}
                            >
                                {isSubmitting ? <Spinner /> : 'Save to Vault'}
                            </Button>
                        </DialogFooter>
                    </DialogContent>
                </Dialog>

                {/* Edit Dialog */}
                    <Dialog open={isEditDialogOpen} onOpenChange={setIsEditDialogOpen}>
                        <DialogContent onKeyDown={submitOnEnter(handleUpdateItem, isSubmitting)} className="bg-slate-900 border-slate-800 text-white sm:max-w-[500px]">
                            <DialogHeader>
                                <DialogTitle>Edit Vault Item</DialogTitle>
                                <DialogDescription className="text-slate-400">
                                    Update the details of this sensitive item.
                                </DialogDescription>
                            </DialogHeader>

                            <div className="space-y-4 py-4">
                                <div className="space-y-2">
                                    <Label>Item Name</Label>
                                    <Input
                                        value={editForm.name}
                                        onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                                        className="bg-slate-950/50 border-slate-800"
                                    />
                                </div>

                                {editingItem?.item_type === 'CREDENTIAL' && (
                                    <div className="grid grid-cols-2 gap-4">
                                        <div className="space-y-2">
                                            <Label>Username</Label>
                                            <Input
                                                value={editForm.username}
                                                onChange={(e) => setEditForm({ ...editForm, username: e.target.value })}
                                                className="bg-slate-950/50 border-slate-800"
                                            />
                                        </div>
                                        <div className="space-y-2">
                                            <Label>Password</Label>
                                            <Input
                                                type="text"
                                                value={editForm.password}
                                                onChange={(e) => setEditForm({ ...editForm, password: e.target.value })}
                                                className="bg-slate-950/50 border-slate-800"
                                            />
                                        </div>
                                    </div>
                                )}

                                {(editingItem?.item_type === 'KEY' || editingItem?.item_type === 'NOTE') && (
                                    <div className="space-y-2">
                                        <Label>{editingItem.item_type === 'KEY' ? 'Key Content' : 'Secure Note'}</Label>
                                        <Textarea
                                            value={editForm.note}
                                            onChange={(e) => setEditForm({ ...editForm, note: e.target.value })}
                                            className="bg-slate-950/50 border-slate-800 font-mono text-xs h-32"
                                        />
                                    </div>
                                )}

                                <div className="space-y-2">
                                    <Label>Description (Public)</Label>
                                    <Input
                                        value={editForm.description}
                                        onChange={(e) => setEditForm({ ...editForm, description: e.target.value })}
                                        className="bg-slate-950/50 border-slate-800"
                                    />
                                </div>
                            </div>

                            <DialogFooter>
                                <Button variant="ghost" onClick={() => setIsEditDialogOpen(false)} disabled={isSubmitting}>
                                    Cancel
                                </Button>
                                <Button type="submit" className="bg-primary hover:bg-primary/90" onClick={handleUpdateItem} disabled={isSubmitting}>
                                    {isSubmitting ? <Spinner /> : 'Update Item'}
                                </Button>
                            </DialogFooter>
                        </DialogContent>
                    </Dialog>

                {/* The item a link opened (?vaultItemId=) */}
                {focusId && (focusItem ? (
                    <section aria-label="Linked vault item" className="space-y-3 rounded-xl border border-primary/40 bg-primary/5 p-3">
                        <div className="flex items-center gap-2 text-sm">
                            <Lock className="h-4 w-4 shrink-0 text-amber-400" />
                            <span className="shrink-0 font-medium text-white">Linked item</span>
                            <span className="truncate text-slate-400">{focusItem.name}</span>
                            <div className="ml-auto flex shrink-0 items-center gap-1">
                                <PinButton kind="vault_item" id={focusItem.id} label={focusItem.name} engagementId={engagementId} engagementName={engagement?.name} />
                                <Button aria-label="Close linked item" variant="ghost" size="icon" className="h-8 w-8 text-slate-500 hover:text-white" onClick={closeFocus}>
                                    <X className="h-4 w-4" />
                                </Button>
                            </div>
                        </div>
                        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                            <VaultItemCard
                                item={{ ...focusItem, _noteCount: noteCountByVaultItem[focusItem.id] || 0 }}
                                engagementId={engagementId}
                                getItemIcon={getItemIcon}
                                handleDeleteItem={handleDeleteItem}
                                togglePassword={togglePassword}
                                copyToClipboard={copyToClipboard}
                                revealedItems={revealedItems}
                                revealAndGet={revealAndGet}
                                copiedId={copiedId}
                                handleSecureDownload={handleSecureDownload}
                                onEdit={handleEditItem}
                                onLink={handleOpenLinkDialog}
                                engagementName={engagement?.name}
                            />
                        </div>
                    </section>
                ) : (focusFailed || (focusFetched && !focusItem)) ? (
                    <div className="flex items-center gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-3 text-sm text-slate-400">
                        <AlertCircle className="h-4 w-4 shrink-0 text-amber-500" />
                        That vault item no longer exists, or you can&apos;t see it.
                        <Button variant="ghost" size="sm" className="ml-auto" onClick={closeFocus}>Dismiss</Button>
                    </div>
                ) : null)}

                {/* Content List */}
                <LoadSwap loading={isLoading}>
                    {isLoading ? (
                        // The chosen view's shape, so the warning below stays put.
                        viewMode === 'tile'
                            ? <CardGridSkeleton count={expected.rows} cardHeight={262} emptyHeight={180} label="Loading vault items" />
                            : <TableRowsSkeleton rows={expected.rows} headerHeight={27} rowHeight={50} gap={6} emptyHeight={180} label="Loading vault items" />
                    ) : loadFailed ? (
                        <QueryError title="Couldn't load vault items" error={loadError} onRetry={() => { void refetchList(); }} />
                    ) : processedItems.length === 0 ? (
                        <EmptyState icon={Shield}
                            title={!vaultFacets?.total ? 'No vault items yet' : 'No vault items match your search or filters'}
                            description={!vaultFacets?.total ? 'Start storing sensitive items for the team.' : undefined} />
                    ) : viewMode === 'tile' ? (
                        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                            {processedItems.map((item) => (
                                <VaultItemCard
                                    key={item.id}
                                    item={{ ...item, _noteCount: noteCountByVaultItem[item.id] || 0 }}
                                    engagementId={engagementId}
                                    getItemIcon={getItemIcon}
                                    handleDeleteItem={handleDeleteItem}
                                    togglePassword={togglePassword}
                                    copyToClipboard={copyToClipboard}
                                    revealedItems={revealedItems}
                                    revealAndGet={revealAndGet}
                                    copiedId={copiedId}
                                    handleSecureDownload={handleSecureDownload}
                                    onEdit={handleEditItem}
                                    onLink={handleOpenLinkDialog}
                                    engagementName={engagement?.name}
                                />
                            ))}
                        </div>
                    ) : (
                        <div className="space-y-1.5">
                            {/* Table header */}
                            <div className="flex items-center gap-3 px-4 py-1.5 text-[10px] uppercase tracking-wider text-slate-600 font-bold">
                                <span className="w-48 flex-shrink-0">Name</span>
                                <span className="w-24 flex-shrink-0">Type</span>
                                <span className="flex-[2] min-w-0">Content / Username</span>
                                <span className="flex-[2] min-w-0">Password</span>
                                <span className="w-28 flex-shrink-0">Links</span>
                                <span className="w-40 flex-shrink-0">Created</span>
                                <span className="w-8 flex-shrink-0"></span>
                            </div>
                            {processedItems.map((item) => (
                                <VaultItemRow
                                    key={item.id}
                                    item={{ ...item, _noteCount: noteCountByVaultItem[item.id] || 0 }}
                                    engagementId={engagementId}
                                    getItemIcon={getItemIcon}
                                    handleDeleteItem={handleDeleteItem}
                                    togglePassword={togglePassword}
                                    copyToClipboard={copyToClipboard}
                                    revealedItems={revealedItems}
                                    revealAndGet={revealAndGet}
                                    copiedId={copiedId}
                                    handleSecureDownload={handleSecureDownload}
                                    onEdit={handleEditItem}
                                    onLink={handleOpenLinkDialog}
                                    engagementName={engagement?.name}
                                />
                            ))}
                        </div>
                    )}
                </LoadSwap>
                <ListPagination
                    {...paging.pager} total={isLoading ? (expected.total ?? 0) : vaultTotal} isFetching={vaultFetching} placeholder={isLoading}
                />

                <div className="bg-amber-500/5 border border-amber-500/20 rounded-2xl p-4 flex gap-4">
                    <AlertCircle className="h-5 w-5 text-amber-500 shrink-0" />
                    <div>
                        <h4 className="text-sm font-bold text-amber-500">Security Warning</h4>
                        <p className="text-xs text-amber-500/70 mt-0.5">
                            Items in the vault are accessible to all operators assigned to this engagement.
                            Activity logs track who views or modifies these secrets.
                        </p>
                    </div>
                </div>
            </div>

            {/* Link Dialog — unified shared modal */}
            {linkingItem && (
                <LinkEntityDialog
                    open={isLinkDialogOpen}
                    onOpenChange={setIsLinkDialogOpen}
                    engagementId={engagementId}
                    entityType="vault_item"
                    entityId={linkingItem.id}
                    entityName={linkingItem.name}
                    linkedIds={linkingItemLinkedIds}
                    onLink={handleEntityLink}
                    onUnlink={handleEntityUnlink}
                />
            )}

            <ConfirmDialog />
        </>
        )}
        </>
    );
}

