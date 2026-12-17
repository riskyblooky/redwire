/**
 * operators-management.tsx — the admin console's Operators (User Management) tab.
 *
 * Server-paged user table: sortable headers, server-side filters (status,
 * online, auth provider, 2FA, group, role, search) kept in the URL under
 * `op_*` keys (the admin page owns `tab`), CSV export of the filtered list,
 * and bulk actions on ticked rows (add to / remove from a group, enable,
 * disable, sign out everywhere). Each bulk action is shown only to holders
 * of the permission its single-user form needs; the server skips, with a
 * reason, your own account, the last admin and accounts outside your
 * user-manager ceiling.
 */
'use client';

import { useEffect, useState } from 'react';
import { format, formatDistanceToNow } from 'date-fns';
import { toast } from 'sonner';
import {
    AlertTriangle, ArrowDown, ArrowUp, Check, CheckCircle2, ChevronsUpDown, Clock, Download, Filter, Key,
    LogOut, MoreVertical, Pencil, Plus, Search, Settings, Shield, ShieldCheck, Trash2, UserCheck, UserMinus,
    UserPlus, Users, X,
} from 'lucide-react';

import {
    useAdminConfig, useAdminUsersPage, useAdminUsersSummary, useBulkUserAction, useCreateUser, useDeleteUser,
    useResetPassword, useUpdateUser, exportAdminUsersCsv,
    type AdminUser, type AdminUserFilters, type BulkUserAction, type BulkUserResult,
} from '@/lib/hooks/use-admin';
import { useGroups } from '@/lib/hooks/use-admin-permissions';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { hasNonDefault, type ParamSpec } from '@/lib/list-params';
import { User, UserRole } from '@/lib/hooks/use-auth';
import { useAuthStore } from '@/stores/auth-store';
import { apiErrorMessage } from '@/lib/api';
import { parseUTCDate, cn, pluralize } from '@/lib/utils';
import { formatDateTime } from '@/lib/dates';
import { copyText } from '@/lib/clipboard';

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Label } from '@/components/ui/label';
import { Input } from '@/components/ui/input';
import { Checkbox } from '@/components/ui/checkbox';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
    DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { UserAvatar } from '@/components/ui/user-avatar';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { ListPagination } from '@/components/ui/list-pagination';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import { afterMenuClose } from '@/lib/after-menu-close';

// Platform-role badge styling. Covers every UserRole so the users table shows
// the real role (Operator / Team Lead / …) instead of a generic "User".
const ROLE_BADGE: Record<string, { label: string; className: string }> = {
    admin:           { label: 'Admin',       className: 'bg-purple-500/10 text-purple-400 border-purple-500/20' },
    read_only_admin: { label: 'RO Admin',    className: 'bg-blue-500/10 text-blue-400 border-blue-500/20' },
    team_lead:       { label: 'Team Lead',   className: 'bg-indigo-500/10 text-indigo-400 border-indigo-500/20' },
    operator:        { label: 'Operator',    className: 'bg-slate-500/10 text-slate-300 border-slate-600/40' },
    read_only:       { label: 'Read-Only',   className: 'bg-slate-500/10 text-slate-400 border-slate-700' },
};

const PROVIDER_LABEL: Record<string, string> = { local: 'Local', ldap: 'LDAP', saml: 'SAML' };

const SORTS = ['created_at', 'username', 'role', 'auth_provider', 'totp_enabled', 'last_active'] as const;
const TRI = ['all', 'yes', 'no'] as const;

/** URL state, under `op_` so it never collides with the admin page's `tab`. */
const SPEC = {
    q: { kind: 'string' },
    role: { kind: 'array', values: Object.keys(ROLE_BADGE) },
    status: { kind: 'enum', values: ['all', 'enabled', 'disabled'], default: 'all' },
    online: { kind: 'enum', values: TRI, default: 'all' },
    provider: { kind: 'enum', values: ['all', 'local', 'ldap', 'saml'], default: 'all' },
    mfa: { kind: 'enum', values: TRI, default: 'all' },
    group: { kind: 'string', pattern: /^[0-9a-zA-Z-]{1,64}$/ },
    sort: { kind: 'enum', values: SORTS, default: 'created_at' },
    dir: { kind: 'enum', values: ['asc', 'desc'], default: 'desc' },
    page: { kind: 'int', default: 1, min: 1 },
    size: { kind: 'int', default: 25, min: 1, max: 500 },
} satisfies ParamSpec;

const COLUMNS: { key: string; label: string; sort?: (typeof SORTS)[number]; className?: string }[] = [
    { key: 'user', label: 'User', sort: 'username' },
    { key: 'groups', label: 'Groups' },
    { key: 'role', label: 'Permissions', sort: 'role' },
    { key: 'auth', label: 'Sign-in', sort: 'auth_provider' },
    { key: 'mfa', label: '2FA', sort: 'totp_enabled' },
    { key: 'status', label: 'Status', sort: 'last_active' },
    { key: 'created', label: 'Created', sort: 'created_at' },
];

const tri = (v: string) => (v === 'yes' ? true : v === 'no' ? false : undefined);

const isOnline = (u: Pick<User, 'last_active'>) =>
    !!u.last_active && parseUTCDate(u.last_active).getTime() > Date.now() - 5 * 60 * 1000;

const BULK_DONE: Record<BulkUserAction, string> = {
    add_group: 'Added to group',
    remove_group: 'Removed from group',
    disable: 'Disabled',
    enable: 'Enabled',
    revoke_sessions: 'Signed out',
};

export function OperatorsManagement() {
    const { user: currentUser } = useAuthStore();
    // Write controls require MANAGE_USERS (a viewer with only VIEW_ALL_USERS
    // sees the list but not the create/edit/delete actions); sign-out is the
    // Security Center's action, so it needs MANAGE_SECURITY_CENTER.
    const canManageUsers = useGlobalPermission('manage_users');
    const canSignOut = useGlobalPermission('manage_security_center');
    const canBulk = canManageUsers || canSignOut;

    const [p, set] = useListParams(SPEC, 'op_');
    const [search, setSearch] = useState(p.q);
    const debounced = useDebounce(search, 300);
    useEffect(() => { if (debounced !== p.q) set({ q: debounced }); }, [debounced]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearch(p.q); }, [p.q]);

    const filters: AdminUserFilters = {
        q: p.q || undefined,
        role: p.role.length ? p.role : undefined,
        is_active: p.status === 'all' ? undefined : p.status === 'enabled',
        online: tri(p.online),
        auth_provider: p.provider === 'all' ? undefined : p.provider,
        totp_enabled: tri(p.mfa),
        group_id: p.group || undefined,
        sort_by: p.sort,
        sort_order: p.dir as 'asc' | 'desc',
    };
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.operators.max, page: p.page, size: p.size, setPage: (n) => set({ page: n }), setSize: (n) => set({ size: n }), resetKey: p });
    const paged = useAdminUsersPage(filters, paging.infinite ? 1 : p.page, paging.request.limit);
    const users = paged.data?.items ?? [];
    const total = paged.data?.total ?? 0;
    const { data: summary } = useAdminUsersSummary();
    const { data: groups } = useGroups();
    // The edit dialog hides the system Administrators group; so does bulk.
    const assignableGroups = (groups || []).filter((g) => g.name !== 'Administrators');
    const { data: adminConfig } = useAdminConfig();
    const sessionTimeoutMinutes = (adminConfig?.session_timeout_hours ?? 24) * 60;

    const filterKeys = ['role', 'status', 'online', 'provider', 'mfa', 'group'] as const;
    const activeFilterCount = filterKeys.filter((k) => hasNonDefault(SPEC, p, [k])).length;
    const clearFilters = () => set({ role: [], status: 'all', online: 'all', provider: 'all', mfa: 'all', group: '' });
    const toggleRole = (r: string) => set({ role: p.role.includes(r) ? p.role.filter((x) => x !== r) : [...p.role, r] });
    const toggleSort = (key: string) => set({ sort: key, dir: p.sort === key && p.dir === 'asc' ? 'desc' : 'asc' });

    // ── selection + bulk ──
    // Ticked rows survive paging and filtering, like the template libraries.
    const [selected, setSelected] = useState<Set<string>>(() => new Set());
    const toggleSelected = (ids: string[], on: boolean) => setSelected((prev) => {
        const next = new Set(prev);
        ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
        return next;
    });
    const allOnPage = users.length > 0 && users.every((u) => selected.has(u.id));
    const someOnPage = users.some((u) => selected.has(u.id));
    const bulk = useBulkUserAction();
    const [bulkGroup, setBulkGroup] = useState('');
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const runBulk = async (action: BulkUserAction, groupId?: string) => {
        const ids = [...selected];
        const n = ids.length;
        const accounts = `${n} ${pluralize(n, 'account')}`;
        if (action === 'disable' && !(await confirm({
            title: 'Disable Accounts',
            description: `Disable ${accounts}? They are signed out everywhere and can't sign in until re-enabled. Your own account and the last admin are skipped.`,
            confirmLabel: 'Disable', variant: 'destructive',
        }))) return;
        if (action === 'revoke_sessions' && !(await confirm({
            title: 'Sign Out Everywhere',
            description: `End every session of ${accounts}? API tokens are not affected. Your own account is skipped.`,
            confirmLabel: 'Sign out', variant: 'warning',
        }))) return;
        try {
            const res: BulkUserResult = await bulk.mutateAsync({ action, user_ids: ids, group_id: groupId });
            const skipped = res.skipped;
            const msg = `${BULK_DONE[action]}: ${res.updated.length} ${pluralize(res.updated.length, 'account')}`
                + (skipped.length ? `, ${skipped.length} skipped` : '');
            const description = skipped.length
                ? skipped.slice(0, 5).map((s) => `${s.username || s.user_id}: ${s.reason}`).join('\n')
                  + (skipped.length > 5 ? `\n…and ${skipped.length - 5} more` : '')
                : undefined;
            (res.updated.length ? toast.success : toast.warning)(msg, { description });
            setSelected(new Set());
            setBulkGroup('');
        } catch (error) {
            toast.error(getErrorMessage(error, 'Bulk action failed'));
        }
    };

    const [exporting, setExporting] = useState(false);
    const onExport = async () => {
        setExporting(true);
        try {
            await exportAdminUsersCsv(filters);
        } catch (error) {
            toast.error(getErrorMessage(error, 'Export failed'));
        } finally {
            setExporting(false);
        }
    };

    // ── single-user actions (unchanged) ──
    const updateUser = useUpdateUser();
    const deleteUser = useDeleteUser();
    const resetPassword = useResetPassword();
    const createUser = useCreateUser();

    const [isCreateDialogOpen, setIsCreateDialogOpen] = useState(false);
    const [createForm, setCreateForm] = useState({
        username: '',
        email: '',
        password: '',
        full_name: '',
        role: UserRole.OPERATOR,
    });
    const [createFormError, setCreateFormError] = useState<string | null>(null);

    const handleCreateUser = async () => {
        setCreateFormError(null);
        if (!createForm.username || !createForm.email || !createForm.password) {
            setCreateFormError('Username, email, and password are required.');
            return;
        }
        try {
            await createUser.mutateAsync(createForm);
            toast.success(`User '${createForm.username}' created`);
            setIsCreateDialogOpen(false);
            setCreateForm({ username: '', email: '', password: '', full_name: '', role: UserRole.OPERATOR });
        } catch (error) {
            setCreateFormError(apiErrorMessage(error, 'Failed to create user'));
        }
    };

    const [selectedUser, setSelectedUser] = useState<User | null>(null);
    const [isEditDialogOpen, setIsEditDialogOpen] = useState(false);
    const [editForm, setEditForm] = useState<{ role: UserRole; groupIds: string[] }>({
        role: UserRole.OPERATOR,
        groupIds: [],
    });
    const [tempPassword, setTempPassword] = useState<string | null>(null);
    const [isPasswordDialogOpen, setIsPasswordDialogOpen] = useState(false);

    const handleEditClick = (user: User) => {
        setSelectedUser(user);
        setEditForm({
            role: (user.role as UserRole) || UserRole.OPERATOR,
            groupIds: user.groups?.map((g) => g.id) || [],
        });
        setIsEditDialogOpen(true);
    };

    const handleUpdateUser = async () => {
        if (!selectedUser) return;
        try {
            await updateUser.mutateAsync({
                userId: selectedUser.id,
                data: { role: editForm.role, group_ids: editForm.groupIds },
            });
            toast.success('User updated');
            setIsEditDialogOpen(false);
        } catch {
            toast.error('Failed to update user');
        }
    };

    const handleStatusToggle = async (user: User) => {
        try {
            await updateUser.mutateAsync({ userId: user.id, data: { is_active: !user.is_active } });
            toast.success(`User account ${!user.is_active ? 'enabled' : 'disabled'}`);
        } catch {
            toast.error('Failed to update user status');
        }
    };

    const handleDelete = async (userId: string) => {
        const confirmed = await confirm({
            title: 'Delete User',
            description: 'Are you sure you want to delete this user? This action cannot be undone.',
        });
        if (!confirmed) return;
        try {
            await deleteUser.mutateAsync(userId);
            toast.success('User deleted');
        } catch (error) {
            toast.error(getErrorMessage(error, 'Failed to delete user'));
        }
    };

    const handleResetPassword = async (userId: string) => {
        const confirmed = await confirm({
            title: 'Reset Password',
            description: 'Are you sure you want to reset this user\'s password? A temporary one will be generated.',
            variant: 'warning',
            confirmLabel: 'Reset Password',
        });
        if (!confirmed) return;
        try {
            const result = await resetPassword.mutateAsync(userId);
            setTempPassword(result.temporary_password);
            setIsPasswordDialogOpen(true);
            toast.success('Password reset');
        } catch (error) {
            toast.error(getErrorMessage(error, 'Failed to reset password'));
        }
    };

    const hasFilters = !!p.q || activeFilterCount > 0;
    const colSpan = COLUMNS.length + 1 + (canBulk ? 1 : 0);

    return (
        <>
            <div className="grid gap-4 md:grid-cols-3">
                <Card className="border-slate-800 bg-slate-900/50">
                    <CardHeader className="flex flex-row items-center justify-between pb-2">
                        <CardTitle className="text-sm font-medium text-slate-300">Total Users</CardTitle>
                        <Users className="h-4 w-4 text-blue-400" />
                    </CardHeader>
                    <CardContent>
                        <div className="text-2xl font-bold text-white">{summary?.total ?? 0}</div>
                    </CardContent>
                </Card>
                <Card className="border-slate-800 bg-slate-900/50">
                    <CardHeader className="flex flex-row items-center justify-between pb-2">
                        <CardTitle className="text-sm font-medium text-slate-300">Operators Online</CardTitle>
                        <CheckCircle2 className="h-4 w-4 text-green-400" />
                    </CardHeader>
                    <CardContent>
                        <div className="text-2xl font-bold text-white">{summary?.online ?? 0}</div>
                    </CardContent>
                </Card>
                <Card className="border-slate-800 bg-slate-900/50">
                    <CardHeader className="flex flex-row items-center justify-between pb-2">
                        <CardTitle className="text-sm font-medium text-slate-300">Admins</CardTitle>
                        <Shield className="h-4 w-4 text-primary" />
                    </CardHeader>
                    <CardContent>
                        <div className="text-2xl font-bold text-white">{summary?.admins ?? 0}</div>
                    </CardContent>
                </Card>
            </div>

            <Card className="border-slate-800 bg-slate-900/50">
                <CardHeader>
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div>
                            <CardTitle className="text-white">User Management</CardTitle>
                            <CardDescription>Manage user access and global permissions</CardDescription>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                            <div className="relative">
                                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
                                <Input
                                    value={search}
                                    onChange={(e) => setSearch(e.target.value)}
                                    placeholder="Search users…"
                                    aria-label="Search users"
                                    className="h-9 w-56 bg-slate-950 border-slate-700 pl-8 text-sm text-slate-200 placeholder:text-slate-500"
                                />
                                {search && (
                                    <button aria-label="Clear search" onClick={() => setSearch('')} className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300" title="Clear search">
                                        <X className="h-3.5 w-3.5" />
                                    </button>
                                )}
                            </div>
                            <Popover>
                                <PopoverTrigger asChild>
                                    <Button variant="outline" size="sm" className={cn('h-9 gap-1.5 border-slate-700', activeFilterCount > 0 ? 'text-primary border-primary/40 bg-primary/5' : 'text-slate-400')}>
                                        <Filter className="h-3.5 w-3.5" />
                                        Filters
                                        {activeFilterCount > 0 && <Badge className="ml-1 h-4 min-w-4 px-1 bg-primary/20 text-primary border-0 text-[10px]">{activeFilterCount}</Badge>}
                                    </Button>
                                </PopoverTrigger>
                                <PopoverContent align="end" className="w-80 bg-slate-900 border-slate-800 text-slate-200">
                                    <div className="space-y-4">
                                        <div className="flex items-center justify-between">
                                            <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Filters</span>
                                            {activeFilterCount > 0 && (
                                                <button onClick={clearFilters} className="text-[11px] text-primary hover:underline">Clear all</button>
                                            )}
                                        </div>
                                        <div className="space-y-1.5">
                                            <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Role</span>
                                            <div className="grid grid-cols-2 gap-1.5">
                                                {Object.entries(ROLE_BADGE).map(([value, meta]) => (
                                                    <label key={value} className="flex cursor-pointer items-center gap-2 text-xs text-slate-300">
                                                        <Checkbox checked={p.role.includes(value)} onCheckedChange={() => toggleRole(value)} />
                                                        {meta.label}
                                                    </label>
                                                ))}
                                            </div>
                                        </div>
                                        <Segmented label="Status" value={p.status} onChange={(v) => set({ status: v })}
                                            options={[['all', 'All'], ['enabled', 'Enabled'], ['disabled', 'Disabled']]} />
                                        <Segmented label="Online now" value={p.online} onChange={(v) => set({ online: v })}
                                            options={[['all', 'All'], ['yes', 'Online'], ['no', 'Offline']]} />
                                        <Segmented label="Two-factor" value={p.mfa} onChange={(v) => set({ mfa: v })}
                                            options={[['all', 'All'], ['yes', 'On'], ['no', 'Off']]} />
                                        <Segmented label="Sign-in" value={p.provider} onChange={(v) => set({ provider: v })}
                                            options={[['all', 'All'], ['local', 'Local'], ['ldap', 'LDAP'], ['saml', 'SAML']]} />
                                        <div className="space-y-1.5">
                                            <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Group</span>
                                            <Select value={p.group || 'all'} onValueChange={(v) => set({ group: v === 'all' ? '' : v })}>
                                                <SelectTrigger className="h-8 bg-slate-950 border-slate-700 text-xs"><SelectValue /></SelectTrigger>
                                                <SelectContent className="bg-slate-900 border-slate-800 text-slate-200">
                                                    <SelectItem value="all">All groups</SelectItem>
                                                    {(groups || []).map((g) => (
                                                        <SelectItem key={g.id} value={g.id}>{g.name}</SelectItem>
                                                    ))}
                                                </SelectContent>
                                            </Select>
                                        </div>
                                    </div>
                                </PopoverContent>
                            </Popover>
                            <Button variant="outline" size="sm" onClick={onExport} disabled={exporting}
                                className="h-9 gap-1.5 border-slate-700 text-slate-400" title="Download the filtered list as CSV">
                                {exporting ? <Spinner /> : <Download className="h-3.5 w-3.5" />}
                                Export CSV
                            </Button>
                            {canManageUsers && (
                                <Button onClick={() => setIsCreateDialogOpen(true)} className="bg-primary hover:bg-primary/90 gap-2" size="sm">
                                    <Plus className="h-4 w-4" />
                                    Add User
                                </Button>
                            )}
                        </div>
                    </div>
                </CardHeader>
                <CardContent>
                    {canBulk && selected.size > 0 && (
                        <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-2 text-xs" role="region" aria-label="Bulk actions">
                            <span className="font-semibold text-slate-200">{selected.size} selected</span>
                            <button onClick={() => setSelected(new Set())} className="text-primary hover:underline">Clear</button>
                            <span className="mx-1 h-4 w-px bg-slate-700" />
                            {canManageUsers && (
                                <>
                                    <Select value={bulkGroup} onValueChange={setBulkGroup}>
                                        <SelectTrigger className="h-8 w-44 bg-slate-950 border-slate-700 text-xs" aria-label="Group for bulk change">
                                            <SelectValue placeholder="Choose a group…" />
                                        </SelectTrigger>
                                        <SelectContent className="bg-slate-900 border-slate-800 text-slate-200">
                                            {assignableGroups.map((g) => (
                                                <SelectItem key={g.id} value={g.id}>{g.name}</SelectItem>
                                            ))}
                                        </SelectContent>
                                    </Select>
                                    <Button size="sm" variant="outline" className="h-8 gap-1.5 border-slate-700" disabled={!bulkGroup || bulk.isPending}
                                        onClick={() => runBulk('add_group', bulkGroup)}>
                                        <UserPlus className="h-3.5 w-3.5 text-primary" /> Add to group
                                    </Button>
                                    <Button size="sm" variant="outline" className="h-8 gap-1.5 border-slate-700" disabled={!bulkGroup || bulk.isPending}
                                        onClick={() => runBulk('remove_group', bulkGroup)}>
                                        <UserMinus className="h-3.5 w-3.5 text-primary" /> Remove from group
                                    </Button>
                                    <span className="mx-1 h-4 w-px bg-slate-700" />
                                    <Button size="sm" variant="outline" className="h-8 gap-1.5 border-slate-700" disabled={bulk.isPending}
                                        onClick={() => runBulk('enable')}>
                                        <UserCheck className="h-3.5 w-3.5 text-green-400" /> Enable
                                    </Button>
                                    <Button size="sm" variant="outline" className="h-8 gap-1.5 border-slate-700" disabled={bulk.isPending}
                                        onClick={() => runBulk('disable')}>
                                        <UserMinus className="h-3.5 w-3.5 text-amber-400" /> Disable
                                    </Button>
                                </>
                            )}
                            {canSignOut && (
                                <Button size="sm" variant="outline" className="h-8 gap-1.5 border-slate-700" disabled={bulk.isPending}
                                    onClick={() => runBulk('revoke_sessions')}>
                                    <LogOut className="h-3.5 w-3.5 text-red-400" /> Sign out everywhere
                                </Button>
                            )}
                            {bulk.isPending && <Spinner />}
                        </div>
                    )}
                    <Table>
                        <TableHeader>
                            <TableRow className="border-slate-800 hover:bg-slate-900/50">
                                {canBulk && (
                                    <TableHead className="w-10">
                                        <Checkbox
                                            checked={allOnPage ? true : someOnPage ? 'indeterminate' : false}
                                            aria-label="Select all on this page"
                                            onCheckedChange={(v) => toggleSelected(users.map((u) => u.id), v === true)}
                                        />
                                    </TableHead>
                                )}
                                {COLUMNS.map((col) => {
                                    if (!col.sort) return <TableHead key={col.key} className="text-slate-400">{col.label}</TableHead>;
                                    const active = p.sort === col.sort;
                                    const SortIcon = active ? (p.dir === 'asc' ? ArrowUp : ArrowDown) : ChevronsUpDown;
                                    return (
                                        <TableHead key={col.key} className="text-slate-400"
                                            aria-sort={active ? (p.dir === 'asc' ? 'ascending' : 'descending') : undefined}>
                                            <button type="button" onClick={() => toggleSort(col.sort!)}
                                                className={cn('inline-flex items-center gap-1 whitespace-nowrap hover:text-white transition-colors', active && 'text-white')}>
                                                {col.label}
                                                <SortIcon className={cn('h-3.5 w-3.5', !active && 'opacity-40')} />
                                            </button>
                                        </TableHead>
                                    );
                                })}
                                <TableHead className="text-slate-400 text-right">Actions</TableHead>
                            </TableRow>
                        </TableHeader>
                        <TableBody>
                            {users.map((user) => (
                                <OperatorRow
                                    key={user.id}
                                    user={user}
                                    selectable={canBulk}
                                    selected={selected.has(user.id)}
                                    onSelect={(on) => toggleSelected([user.id], on)}
                                    sessionTimeoutMinutes={sessionTimeoutMinutes}
                                    canManage={canManageUsers && user.can_manage}
                                    isSelf={user.id === currentUser?.id}
                                    onEdit={() => handleEditClick(user)}
                                    onResetPassword={() => handleResetPassword(user.id)}
                                    onToggleStatus={() => handleStatusToggle(user)}
                                    onDelete={() => handleDelete(user.id)}
                                />
                            ))}
                            {paged.isError && (
                                <TableRow className="border-slate-800 hover:bg-transparent">
                                    <TableCell colSpan={colSpan}>
                                        <QueryError title="Couldn't load the users" error={paged.error} onRetry={() => { void paged.refetch(); }} />
                                    </TableCell>
                                </TableRow>
                            )}
                            {!paged.isLoading && !paged.isError && users.length === 0 && (
                                <TableRow className="border-slate-800 hover:bg-transparent">
                                    <TableCell colSpan={colSpan} className="py-10 text-center text-sm text-slate-500">
                                        {hasFilters ? 'No users match the current search / filters.' : 'No users found.'}
                                    </TableCell>
                                </TableRow>
                            )}
                            {paged.isLoading && (
                                <TableRow className="border-slate-800 hover:bg-transparent">
                                    <TableCell colSpan={colSpan} className="py-10 text-center text-sm text-slate-500">
                                        <Spinner className="mx-auto" />
                                    </TableCell>
                                </TableRow>
                            )}
                        </TableBody>
                    </Table>
                    <ListPagination {...paging.pager} total={total} isFetching={paged.isFetching} />
                </CardContent>
            </Card>

            {/* Edit User Dialog */}
            <Dialog open={isEditDialogOpen} onOpenChange={setIsEditDialogOpen}>
                <DialogContent className="bg-slate-950 border-slate-800 sm:max-w-[425px]">
                    <DialogHeader>
                        <DialogTitle className="text-white flex items-center gap-2">
                            <Settings className="h-5 w-5 text-primary" />
                            Edit User: {selectedUser?.username}
                        </DialogTitle>
                        <DialogDescription className="text-slate-400">
                            Manage admin access and permission groups.
                        </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-6 py-4">
                        <div className="space-y-2 p-3 rounded-lg border border-slate-800 bg-slate-900/30">
                            <Label className="text-slate-300 flex items-center gap-2">
                                <Shield className="h-4 w-4 text-primary" />
                                Platform Role
                            </Label>
                            <p className="text-[11px] text-slate-500">Built-in access level. Group permissions add feature access on top. Team Lead and the Admin roles get platform-wide access (e.g. all engagements).</p>
                            <Select
                                value={editForm.role}
                                onValueChange={(val) => setEditForm({ ...editForm, role: val as UserRole })}
                                disabled={selectedUser?.id === currentUser?.id}
                            >
                                <SelectTrigger className="bg-slate-900 border-slate-700 text-white">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent className="bg-slate-950 border-slate-800">
                                    <SelectItem value={UserRole.OPERATOR} className="text-slate-300">Operator</SelectItem>
                                    <SelectItem value={UserRole.TEAM_LEAD} className="text-slate-300">Team Lead</SelectItem>
                                    <SelectItem value={UserRole.READ_ONLY_ADMIN} className="text-slate-300">Read-Only Admin</SelectItem>
                                    <SelectItem value={UserRole.ADMIN} className="text-slate-300">Admin</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>

                        <div className="space-y-3">
                            <Label className="text-slate-300">Groups</Label>
                            <p className="text-[11px] text-slate-500">Groups control feature permissions across the platform. Manage group permissions in the Permissions tab.</p>
                            <div className="grid grid-cols-1 gap-1 p-3 rounded-lg border border-slate-800 bg-slate-900/30 max-h-[220px] overflow-y-auto">
                                {assignableGroups.map((group) => (
                                    <div key={group.id} className="flex items-center gap-3 py-1.5 px-1 rounded hover:bg-slate-800/40 transition-colors">
                                        <Checkbox
                                            id={`group-${group.id}`}
                                            checked={editForm.groupIds.includes(group.id)}
                                            onCheckedChange={(checked) => {
                                                const newGroups = checked
                                                    ? [...editForm.groupIds, group.id]
                                                    : editForm.groupIds.filter((id) => id !== group.id);
                                                setEditForm({ ...editForm, groupIds: newGroups });
                                            }}
                                            className="border-slate-700 data-[state=checked]:bg-primary"
                                        />
                                        <div className="flex flex-col">
                                            <Label htmlFor={`group-${group.id}`} className="text-sm text-slate-300 cursor-pointer flex items-center gap-2">
                                                {group.name}
                                                {group.is_default && (
                                                    <Badge variant="outline" className="text-[9px] py-0 px-1 border-primary/30 text-primary">Default</Badge>
                                                )}
                                                {group.is_system && (
                                                    <Badge variant="outline" className="text-[9px] py-0 px-1 border-amber-500/30 text-amber-400">System</Badge>
                                                )}
                                            </Label>
                                            {group.description && (
                                                <span className="text-[10px] text-slate-500">{group.description}</span>
                                            )}
                                            <span className="text-[10px] text-slate-600">
                                                {group.permissions?.length || 0} {pluralize((group.permissions?.length || 0), 'permission')}
                                            </span>
                                        </div>
                                    </div>
                                ))}
                                {(!groups || groups.length === 0) && (
                                    <p className="text-xs text-slate-500 italic">No groups defined. Create groups in the Permissions tab.</p>
                                )}
                            </div>
                        </div>
                    </div>
                    <div className="flex justify-end gap-3 mt-4">
                        <Button variant="ghost" onClick={() => setIsEditDialogOpen(false)}>Cancel</Button>
                        <Button onClick={handleUpdateUser} className="bg-primary hover:bg-primary/90">Save Changes</Button>
                    </div>
                </DialogContent>
            </Dialog>

            {/* Password Reset Success Dialog */}
            <Dialog open={isPasswordDialogOpen} onOpenChange={setIsPasswordDialogOpen}>
                <DialogContent className="bg-slate-950 border-slate-800 sm:max-w-[400px]">
                    <DialogHeader>
                        <DialogTitle className="text-white flex items-center gap-2">
                            <Key className="h-5 w-5 text-amber-400" />
                            Temporary Password Generated
                        </DialogTitle>
                        <DialogDescription className="text-slate-200">
                            Please copy this temporary password and provide it to the user.
                            They will need to log in with this password and should change it immediately.
                        </DialogDescription>
                    </DialogHeader>
                    <div className="py-6">
                        <div className="bg-slate-900 border border-slate-800 p-4 rounded-xl flex items-center justify-between group">
                            <code className="text-xl font-mono text-amber-400 select-all">{tempPassword}</code>
                            <Button aria-label="Copy password" variant="ghost" size="icon"
                                onClick={async () => {
                                    if (tempPassword && await copyText(tempPassword)) toast.success('Copied to clipboard');
                                }}>
                                <Check className="h-4 w-4 text-slate-400 group-hover:text-white" />
                            </Button>
                        </div>
                    </div>
                    <div className="flex justify-end">
                        <Button className="bg-amber-600 hover:bg-amber-500 text-white" onClick={() => setIsPasswordDialogOpen(false)}>
                            Done
                        </Button>
                    </div>
                </DialogContent>
            </Dialog>

            <ConfirmDialog />

            {/* Create User Dialog */}
            <Dialog open={isCreateDialogOpen} onOpenChange={(open) => { setIsCreateDialogOpen(open); setCreateFormError(null); }}>
                <DialogContent className="bg-slate-950 border-slate-800 sm:max-w-[440px]">
                    <DialogHeader>
                        <DialogTitle className="text-white flex items-center gap-2">
                            <Users className="h-5 w-5 text-primary" />
                            Create Local User
                        </DialogTitle>
                        <DialogDescription className="text-slate-400">
                            Create a new local account. The user can log in immediately with these credentials.
                        </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-4 py-2">
                        <div className="grid grid-cols-2 gap-3">
                            <div className="space-y-1.5">
                                <Label className="text-slate-300 text-xs">Username *</Label>
                                <Input id="create-username" placeholder="jsmith" value={createForm.username}
                                    onChange={(e) => setCreateForm({ ...createForm, username: e.target.value })}
                                    className="bg-slate-900 border-slate-700 text-white" autoComplete="off" />
                            </div>
                            <div className="space-y-1.5">
                                <Label className="text-slate-300 text-xs">Full Name</Label>
                                <Input id="create-fullname" placeholder="John Smith" value={createForm.full_name}
                                    onChange={(e) => setCreateForm({ ...createForm, full_name: e.target.value })}
                                    className="bg-slate-900 border-slate-700 text-white" />
                            </div>
                        </div>
                        <div className="space-y-1.5">
                            <Label className="text-slate-300 text-xs">Email *</Label>
                            <Input id="create-email" type="email" placeholder="jsmith@company.com" value={createForm.email}
                                onChange={(e) => setCreateForm({ ...createForm, email: e.target.value })}
                                className="bg-slate-900 border-slate-700 text-white" autoComplete="off" />
                        </div>
                        <div className="space-y-1.5">
                            <Label className="text-slate-300 text-xs">Password *</Label>
                            <Input id="create-password" type="password" placeholder="Minimum 8 characters" value={createForm.password}
                                onChange={(e) => setCreateForm({ ...createForm, password: e.target.value })}
                                className="bg-slate-900 border-slate-700 text-white" autoComplete="new-password"
                                onKeyDown={(e) => e.key === 'Enter' && handleCreateUser()} />
                        </div>
                        <div className="space-y-1.5">
                            <Label className="text-slate-300 text-xs">Role</Label>
                            <Select value={createForm.role} onValueChange={(val) => setCreateForm({ ...createForm, role: val as UserRole })}>
                                <SelectTrigger className="bg-slate-900 border-slate-700 text-white">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent className="bg-slate-950 border-slate-800">
                                    <SelectItem value={UserRole.OPERATOR} className="text-slate-300">Operator</SelectItem>
                                    <SelectItem value={UserRole.TEAM_LEAD} className="text-slate-300">Team Lead</SelectItem>
                                    <SelectItem value={UserRole.READ_ONLY_ADMIN} className="text-slate-300">Read-Only Admin</SelectItem>
                                    <SelectItem value={UserRole.ADMIN} className="text-slate-300">Admin</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                        {createFormError && (
                            <p className="text-sm text-red-400 flex items-center gap-1.5">
                                <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                                {createFormError}
                            </p>
                        )}
                    </div>
                    <div className="flex justify-end gap-3 mt-2">
                        <Button variant="ghost" onClick={() => { setIsCreateDialogOpen(false); setCreateFormError(null); }}>
                            Cancel
                        </Button>
                        <Button onClick={handleCreateUser} disabled={createUser.isPending} className="bg-primary hover:bg-primary/90 gap-2">
                            {createUser.isPending ? <Spinner /> : <Plus className="h-4 w-4" />}
                            Create User
                        </Button>
                    </div>
                </DialogContent>
            </Dialog>
        </>
    );
}

/** A labelled row of toggle buttons for a filter with a few values. */
function Segmented<V extends string>({ label, value, onChange, options }: {
    label: string; value: V; onChange: (v: V) => void; options: [V, string][];
}) {
    return (
        <div className="space-y-1.5" role="group" aria-label={label}>
            <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500">{label}</span>
            <div className="flex gap-1">
                {options.map(([v, text]) => (
                    <Button key={v} size="sm" variant={value === v ? 'default' : 'outline'} aria-pressed={value === v}
                        onClick={() => onChange(v)}
                        className={cn('h-7 flex-1 px-1.5 text-xs', value === v ? 'bg-primary hover:bg-primary/90' : 'border-slate-700 text-slate-400')}>
                        {text}
                    </Button>
                ))}
            </div>
        </div>
    );
}

function OperatorRow({
    user, selectable, selected, onSelect, sessionTimeoutMinutes, canManage, isSelf,
    onEdit, onResetPassword, onToggleStatus, onDelete,
}: {
    user: AdminUser;
    selectable: boolean;
    selected: boolean;
    onSelect: (on: boolean) => void;
    sessionTimeoutMinutes: number;
    canManage: boolean;
    isSelf: boolean;
    onEdit: () => void;
    onResetPassword: () => void;
    onToggleStatus: () => void;
    onDelete: () => void;
}) {
    const role = ROLE_BADGE[user.role as string]
        ?? { label: String(user.role || 'Unknown').replace(/_/g, ' '), className: 'border-slate-700 text-slate-400' };
    const provider = user.auth_provider || 'local';
    const lastActive = user.last_active ? parseUTCDate(user.last_active) : null;
    const minutesAgo = lastActive ? (Date.now() - lastActive.getTime()) / (1000 * 60) : null;
    const online = minutesAgo !== null && minutesAgo < 5;
    const away = minutesAgo !== null && minutesAgo >= 5 && minutesAgo < sessionTimeoutMinutes;

    return (
        <TableRow className={cn('border-slate-800 hover:bg-slate-800/50', selected && 'bg-primary/5')}>
            {selectable && (
                <TableCell>
                    <Checkbox checked={selected} aria-label={`Select ${user.username}`} onCheckedChange={(v) => onSelect(v === true)} />
                </TableCell>
            )}
            <TableCell>
                <div className="flex items-center gap-3">
                    <div className="relative">
                        <UserAvatar user={user} className="h-10 w-10" />
                        {isOnline(user) && (
                            <div className="absolute -bottom-0.5 -right-0.5 w-3 h-3 bg-green-500 rounded-full border-2 border-slate-900" title="Active now" />
                        )}
                    </div>
                    <div className="flex flex-col">
                        <span className="font-medium text-white">{user.username}</span>
                        <span className="text-xs text-slate-500">{user.email}</span>
                    </div>
                </div>
            </TableCell>
            <TableCell>
                <div className="flex flex-wrap gap-1 max-w-[200px]">
                    {user.groups?.map((g) => (
                        <Badge key={g.id} variant="secondary" className="text-[10px] bg-primary/10 text-primary border-primary/20">
                            {g.name}
                        </Badge>
                    ))}
                    {(!user.groups || user.groups.length === 0) && (
                        <span className="text-xs text-slate-600 italic text-[10px]">No groups</span>
                    )}
                </div>
            </TableCell>
            <TableCell>
                <Badge className={`text-[10px] ${role.className}`}>{role.label}</Badge>
            </TableCell>
            <TableCell>
                <Badge variant="outline" className="text-[10px] border-slate-700 text-slate-300">
                    {PROVIDER_LABEL[provider] ?? provider.toUpperCase()}
                </Badge>
            </TableCell>
            <TableCell>
                {user.totp_enabled ? (
                    <Badge className="gap-1 bg-green-500/10 text-green-400 border-green-500/20 text-[10px]">
                        <ShieldCheck className="h-3 w-3" /> On
                    </Badge>
                ) : (
                    <Badge variant="outline" className="text-[10px] border-slate-700 text-slate-500">Off</Badge>
                )}
            </TableCell>
            <TableCell>
                <div className="flex flex-col gap-1.5">
                    <div className="flex items-center gap-1.5">
                        {online ? (
                            <Badge className="bg-green-500/10 text-green-400 border-green-500/20 gap-1 py-0.5 text-[10px]">
                                <div className="h-1.5 w-1.5 rounded-full bg-green-500" />
                                ONLINE
                            </Badge>
                        ) : away ? (
                            <Badge className="bg-amber-500/10 text-amber-400 border-amber-500/20 gap-1 py-0.5 text-[10px]">
                                <div className="h-1.5 w-1.5 rounded-full bg-amber-500" />
                                AWAY
                            </Badge>
                        ) : (
                            <Badge variant="outline" className="text-slate-500 border-slate-700 gap-1 py-0.5 text-[10px]">
                                <Clock className="h-2.5 w-2.5" />
                                OFFLINE
                            </Badge>
                        )}
                        <Badge
                            variant={user.is_active ? 'outline' : 'destructive'}
                            className={user.is_active
                                ? 'bg-green-500/10 text-green-400 border-green-500/20 py-0.5 text-[10px]'
                                : 'bg-red-500/10 text-red-400 border-red-500/20 py-0.5 text-[10px]'}
                        >
                            {user.is_active ? 'ENABLED' : 'DISABLED'}
                        </Badge>
                    </div>
                    <span className="text-[10px] text-slate-500 italic ml-0.5">
                        {online && lastActive ? (
                            <span className="flex items-center gap-1">
                                <div className="h-1.5 w-1.5 rounded-full bg-green-500" />
                                {formatDistanceToNow(lastActive, { addSuffix: true })}
                            </span>
                        ) : lastActive ? (
                            formatDistanceToNow(lastActive, { addSuffix: true })
                        ) : (
                            'Logged out'
                        )}
                    </span>
                </div>
            </TableCell>
            <TableCell className="text-slate-400 text-sm whitespace-nowrap">
                <div className="flex flex-col gap-0.5">
                    <span>{format(parseUTCDate(user.created_at), 'MMM d, yyyy')}</span>
                    <span className="text-[10px] text-slate-500 italic">
                        Login: {user.last_login ? formatDateTime(user.last_login) : 'Never'}
                    </span>
                </div>
            </TableCell>
            <TableCell className="text-right">
                {canManage ? (
                    <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                            <Button aria-label="More actions" variant="ghost" size="icon" className="h-8 w-8 hover:bg-slate-800 text-slate-400">
                                <MoreVertical className="h-4 w-4" />
                            </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end" className="bg-slate-950 border-slate-800">
                            <DropdownMenuLabel className="text-slate-400 text-xs">{user.username}</DropdownMenuLabel>
                            <DropdownMenuSeparator className="bg-slate-800" />
                            <DropdownMenuItem onClick={() => afterMenuClose(onEdit)} className="gap-2 cursor-pointer">
                                <Pencil className="h-3.5 w-3.5 text-primary" />
                                Edit Groups
                            </DropdownMenuItem>
                            <DropdownMenuItem onClick={() => afterMenuClose(onResetPassword)} className="gap-2 cursor-pointer">
                                <Key className="h-3.5 w-3.5 text-amber-400" />
                                Reset Password
                            </DropdownMenuItem>
                            <DropdownMenuSeparator className="bg-slate-800" />
                            <DropdownMenuItem onClick={() => afterMenuClose(onToggleStatus)} disabled={isSelf} className="gap-2 cursor-pointer">
                                {user.is_active ? (
                                    <><UserMinus className="h-3.5 w-3.5 text-amber-400" /> Disable Account</>
                                ) : (
                                    <><UserCheck className="h-3.5 w-3.5 text-green-400" /> Enable Account</>
                                )}
                            </DropdownMenuItem>
                            <DropdownMenuItem onClick={() => afterMenuClose(onDelete)} disabled={isSelf} className="gap-2 cursor-pointer text-red-400 focus:text-red-300">
                                <Trash2 className="h-3.5 w-3.5" />
                                Delete User
                            </DropdownMenuItem>
                        </DropdownMenuContent>
                    </DropdownMenu>
                ) : (
                    <span className="text-xs text-slate-600">—</span>
                )}
            </TableCell>
        </TableRow>
    );
}
