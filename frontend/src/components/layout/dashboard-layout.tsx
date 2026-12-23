'use client';

import { userRoleLabel } from '@/lib/user-role';
import { readPref, writePref, readJsonPref, writeJsonPref } from '@/lib/prefs';
import { ReactNode, createContext, useContext, useRef, useCallback, useState, useEffect } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import Link from 'next/link';
import { ErrorBoundary } from '@/components/ui/error-boundary';
import { CommandPalette } from '@/components/command-palette';
import { WhatsNewModal } from '@/components/layout/whats-new-modal';
import { PageHelpButton } from '@/components/layout/page-help-button';
import { useAuthStore } from '@/stores/auth-store';
import { useGlobalPermissions } from '@/lib/hooks/use-permissions';
import { usePageReminders } from '@/lib/hooks/use-page-reminders';
import { PUBLIC_ROUTES } from '@/lib/login-redirect';
import { ADMIN_SURFACE_PERMISSIONS } from '@/lib/admin-tabs';
import { useActivityHeartbeat } from '@/lib/hooks/use-activity-heartbeat';
import { useUsageTracking } from '@/lib/usage';
import {
    LayoutDashboard, Briefcase, Calendar, Settings, LogOut, User, ChevronLeft, BarChart, BookOpen, Tags,
    Building2, Search, Lock, Eye, EyeOff, Bell, ScrollText, CheckCheck, ExternalLink, BellRing, Zap,
    ClipboardCheck, GanttChart, Radar, Server,
    type LucideIcon,
} from 'lucide-react';
import { getPluginIcon } from '@/lib/plugin-icons';
import { Button } from '@/components/ui/button';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Badge } from '@/components/ui/badge';
import { cn, timeAgo } from '@/lib/utils';
import { useAuthedImageUrl } from '@/lib/hooks/use-authed-image';
import EngagementSelector from '@/components/engagement-selector';
import { SidebarNav, SidebarFooterLinks } from '@/components/layout/sidebar-nav';
import { NAV_SECTIONS } from '@/lib/sidebar';
import { useCollaboration } from '@/lib/hooks/use-collaboration';
import { toast } from 'sonner';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { apiErrorMessage } from '@/lib/api';
import { useForceChangePassword } from '@/lib/hooks/use-profile';
import { usePluginNavItems } from '@/lib/hooks/use-plugins';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { useNotifications, useUnreadCount, useMarkRead, useMarkAllRead, useClearAllNotifications } from '@/lib/hooks/use-notifications';
import { NOTIFICATION_PREFERENCES_HREF } from '@/components/notifications/notification-preferences';
import { useQueryClient } from '@tanstack/react-query';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { ReportJobsWatcher } from '@/components/reports/report-jobs-watcher';
import { Spinner } from '@/components/ui/spinner';
import { track } from '@/lib/usage-features';
import { TruncatedText } from '@/components/ui/record-label';

interface NavItem {
    title: string;
    href: string;
    icon: LucideIcon;
    /** Sidebar section id (lib/sidebar.ts NAV_SECTIONS; titles live there). */
    section: string;
    badge?: string;
    adminOnly?: boolean;
    /** Global permission that shows the tab (admins get every view one). */
    permission?: string;
}


const navItems: NavItem[] = [
    { title: 'Dashboard', href: '/dashboard', icon: LayoutDashboard, section: 'work' },
    { title: 'Engagements', href: '/engagements', icon: Briefcase, section: 'work' },
    { title: 'Calendar', href: '/calendar', icon: Calendar, section: 'work', permission: 'calendar_view' },
    { title: 'Planning', href: '/planning', icon: GanttChart, section: 'work', permission: 'planning_view' },
    { title: 'Remediation', href: '/remediation', icon: ClipboardCheck, section: 'work', permission: 'remediation_view' },
    { title: 'Stats', href: '/stats', icon: BarChart, section: 'work', permission: 'stats_view' },
    { title: 'Intelligence', href: '/intelligence', icon: Radar, section: 'knowledge', permission: 'intel_view' },
    { title: 'Templates', href: '/templates', icon: BookOpen, section: 'knowledge', permission: 'template_view' },
    { title: 'Tags', href: '/tags', icon: Tags, section: 'knowledge', permission: 'tag_view' },
    { title: 'Infrastructure', href: '/infrastructure', icon: Server, section: 'operations', permission: 'infra_view' },
    // Everyone: personal rules need no permission; the org-rule view inside
    // the page is gated on automation_view.
    { title: 'Automations', href: '/automations', icon: Zap, section: 'operations' },
    { title: 'Clients', href: '/clients', icon: Building2, section: 'operations', permission: 'client_view' },
    { title: 'Admin', href: '/admin', icon: Settings, section: 'admin', adminOnly: true },
];

interface DashboardLayoutProps {
    children: ReactNode;
}

/** True under a mounted shell: a nested DashboardLayout draws nothing more. */
const InShell = createContext(false);

/** Signed-in routes drawn without the shell: the auth pages and the `/` redirect. */
const BARE_ROUTES = ['/', ...PUBLIC_ROUTES];

/**
 * The app shell, mounted once in the root providers so it stays up across
 * navigations (the sidebar keeps its collapsed state, scroll, open sections
 * and queries; nothing re-animates). Pages still wrap themselves in
 * `<DashboardLayout>`, which is a pass-through under this host. Signed out,
 * and on the auth pages, children render bare.
 *
 * The shell never server-renders (AuthGuard shows its spinner until the
 * session check finishes), so it may read localStorage while rendering.
 */
export function AppShellHost({ children }: { children: ReactNode }) {
    const pathname = usePathname() || '';
    const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
    if (!isAuthenticated || BARE_ROUTES.includes(pathname)) return <>{children}</>;
    return (
        <InShell.Provider value={true}>
            {/* A crash in the shell chrome itself: show the page bare rather
                than fall through to global-error. */}
            <ErrorBoundary fallback={<div className="h-screen overflow-y-auto bg-slate-950">{children}</div>}>
                <DashboardShell>{children}</DashboardShell>
            </ErrorBoundary>
        </InShell.Provider>
    );
}

/**
 * What every signed-in page wraps itself in. Under AppShellHost (always, in
 * the app) it adds nothing; on its own (a test, a page outside the host) it
 * draws the shell itself.
 */
export default function DashboardLayout({ children }: DashboardLayoutProps) {
    const inShell = useContext(InShell);
    if (inShell) return <>{children}</>;
    return (
        <InShell.Provider value={true}>
            <DashboardShell>{children}</DashboardShell>
        </InShell.Provider>
    );
}

/** Last known global permissions per user, so permission-gated sidebar links
 *  are drawn on the first paint. Display only: every page and the server
 *  still check for themselves. */
const navPermsKey = (userId: string) => `redwire_nav_perms:${userId}`;

/** Longest the page is held back waiting for the reminders (slow API). */
const REMINDER_HOLD_MS = 1500;

function DashboardShell({ children }: DashboardLayoutProps) {
    const pathname = usePathname();
    const router = useRouter();
    const { user, logout, mustChangePassword, clearMustChangePassword } = useAuthStore();
    // Report genuine activity (visible tab + recent interaction) so the admin
    // online indicator reflects real usage, not idle open tabs.
    useActivityHeartbeat(!!user);
    // Anonymous feature-usage counts (Admin → Usage); idle unless switched on.
    useUsageTracking(!!user);
    // Read before the first paint (the shell is client-only, see
    // AppShellHost), so a collapsed sidebar starts collapsed instead of
    // opening and animating shut. Toggles are mirrored to localStorage.
    const [collapsed, setCollapsedRaw] = useState(() => readPref('redwire_sidebar_collapsed') === 'true');
    // Page reminders load with the shell (one request for every page). Until
    // they are known the page is laid out but not shown, so a banner that
    // turns out to be on doesn't push the page down when it arrives; capped
    // so a slow API never hides the page for long.
    const reminders = usePageReminders();
    const [reminderWaitOver, setReminderWaitOver] = useState(false);
    useEffect(() => {
        const t = setTimeout(() => setReminderWaitOver(true), REMINDER_HOLD_MS);
        return () => clearTimeout(t);
    }, []);
    const holdPage = reminders.isPending && !reminderWaitOver;
    const setCollapsed = useCallback((v: boolean | ((prev: boolean) => boolean)) => {
        setCollapsedRaw(prev => {
            const next = typeof v === 'function' ? v(prev) : v;
            if (typeof window !== 'undefined') {
                writePref('redwire_sidebar_collapsed', String(next));
            }
            return next;
        });
    }, []);
    const navUserBlobUrl = useAuthedImageUrl(user?.profile_photo);
    const [hoverExpanded, setHoverExpanded] = useState(false);
    const hoverTimeout = useRef<ReturnType<typeof setTimeout> | null>(null);
    const [headerSearch, setHeaderSearch] = useState('');
    const searchInputRef = useRef<HTMLInputElement>(null);

    // Force password change state
    const [fpCurrentPassword, setFpCurrentPassword] = useState('');
    const [fpNewPassword, setFpNewPassword] = useState('');
    const [fpConfirmPassword, setFpConfirmPassword] = useState('');
    const [fpShowCurrent, setFpShowCurrent] = useState(false);
    const [fpShowNew, setFpShowNew] = useState(false);
    const [fpError, setFpError] = useState('');
    const [fpLoading, setFpLoading] = useState(false);
    const forceChangePassword = useForceChangePassword();

    const handleForceChangePassword = async (e: React.FormEvent) => {
        e.preventDefault();
        setFpError('');

        if (fpNewPassword.length < 8) {
            setFpError('New password must be at least 8 characters');
            return;
        }
        if (fpNewPassword !== fpConfirmPassword) {
            setFpError('Passwords do not match');
            return;
        }

        setFpLoading(true);
        try {
            // The hook adopts the new access token (the refresh token is an
            // HttpOnly cookie, GHSA-gv65-p25x-qrqj) and re-reads the user.
            await forceChangePassword.mutateAsync({ current_password: fpCurrentPassword, new_password: fpNewPassword });
            clearMustChangePassword();
            toast.success('Password changed');
        } catch (err) {
            setFpError(apiErrorMessage(err, 'Failed to change password'));
        } finally {
            setFpLoading(false);
        }
    };

    // Visual state: expanded if manually open, OR if collapsed but hovered
    const expanded = !collapsed || hoverExpanded;

    const handleMouseEnter = () => {
        if (!collapsed) return;
        hoverTimeout.current = setTimeout(() => setHoverExpanded(true), 300);
    };

    const handleMouseLeave = () => {
        if (hoverTimeout.current) {
            clearTimeout(hoverTimeout.current);
            hoverTimeout.current = null;
        }
        setHoverExpanded(false);
    };

    // Notification data
    const queryClient = useQueryClient();
    const { data: notifications = [] } = useNotifications(30);
    const { data: unreadCount = 0 } = useUnreadCount();
    const markRead = useMarkRead();
    const markAllRead = useMarkAllRead();
    const clearAll = useClearAllNotifications();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const [notifOpen, setNotifOpen] = useState(false);

    // Listen for user-level notifications via WebSocket
    useCollaboration({
        resourceType: 'user',
        resourceId: user?.id || '',
        enabled: !!user?.id,
        onMessage: (data) => {
            // A report job of yours moved on: refresh the job list now
            // (ReportJobsWatcher announces the finished ones).
            if (data.type === 'report_job_updated') {
                queryClient.invalidateQueries({ queryKey: ['report-jobs'] });
                return;
            }
            if (data.type === 'notification') {
                // Refresh notification queries (list + unread count badge)
                queryClient.invalidateQueries({ queryKey: ['notifications'] });
                const n = data.notification;
                toast.info(n.title, {
                    description: n.message,
                    action: n.link ? {
                        label: 'View',
                        onClick: () => router.push(n.link!),  // checked non-null above
                    } : undefined,
                    duration: 6000,
                });
            }
        },
    });


    const handleNotificationClick = (notif: typeof notifications[0]) => {
        if (!notif.is_read) {
            markRead.mutate(notif.id, { onError: (e) => toast.error(apiErrorMessage(e, 'Could not mark the notification read')) });
        }
        if (notif.link) {
            router.push(notif.link);
        }
        setNotifOpen(false);
    };

    const getEventIcon = (eventType: string) => {
        switch (eventType) {
            case 'engagement_assigned': return '👥';
            case 'engagement_removed': return '🚫';
            case 'finding_created': return '🔍';
            case 'finding_status_changed': return '🔄';
            case 'engagement_status_changed': return '📋';
            case 'password_reset': return '🔑';
            case 'mention': return '💬';
            case 'finding_review_requested': return '👀';
            case 'report_review_requested': return '👀';
            case 'report_reviewed': return '📝';
            case 'template_submitted': return '📥';
            case 'template_reviewed': return '📝';
            case 'domain_expiring': return '⏳';
            case 'server_expiring': return '⏳';
            default: return '🔔';
        }
    };

    const isAdmin = !!user?.reads_admin_settings;
    // The Admin link shows for admins OR anyone holding a delegatable admin-surface
    // permission (the admin page then shows only the tabs they can manage).
    const globalPermsQuery = useGlobalPermissions();
    const userId = user?.id;
    useEffect(() => {
        if (userId && globalPermsQuery.data) writeJsonPref(navPermsKey(userId), globalPermsQuery.data);
    }, [userId, globalPermsQuery.data]);
    const cachedPerms = !globalPermsQuery.data && userId && globalPermsQuery.isPending
        ? readJsonPref<string[] | null>(navPermsKey(userId), null) : null;
    const myGlobalPerms: string[] = globalPermsQuery.data ?? cachedPerms ?? [];
    // First sign-in on this browser (nothing remembered yet): lay the links
    // out but keep them hidden until the permissions arrive, rather than
    // show a short list that then grows.
    const holdNav = !globalPermsQuery.data && globalPermsQuery.isPending && cachedPerms === null;
    const canSeeAdmin = isAdmin || myGlobalPerms.some(p => ADMIN_SURFACE_PERMISSIONS.includes(p));

    const filteredNavItems = navItems.filter(item => {
        if (item.adminOnly && !canSeeAdmin) return false;
        // Until permissions load: the last known set (navPermsKey), else hidden.
        if (item.permission && !myGlobalPerms.includes(item.permission)) return false;
        return true;
    });

    // Fetch plugin nav items
    const { data: pluginNavItems = [] } = usePluginNavItems();
    // The pages "Pin this page" can pin: what the sidebar lists.
    const paletteNavPages = [
        ...filteredNavItems.map(i => ({ href: i.href, title: i.title })),
        ...pluginNavItems.map(p => ({ href: p.path, title: p.label })),
    ];

    const getUserInitials = () => {
        if (!user) return 'U';
        if (user.full_name) {
            const names = user.full_name.split(' ');
            return names.map(n => n[0]).join('').toUpperCase().slice(0, 2);
        }
        return user.username.slice(0, 2).toUpperCase();
    };

    // The command palette owns Cmd/Ctrl+K. This state also lets the ">" button
    // next to the search open it on click.
    const [paletteOpen, setPaletteOpen] = useState(false);

    const handleHeaderSearch = useCallback((e: React.FormEvent) => {
        e.preventDefault();
        if (headerSearch.trim()) {
            router.push(`/search?q=${encodeURIComponent(headerSearch.trim())}`);
            setHeaderSearch('');
        }
    }, [headerSearch, router]);

    return (
        <div className="flex h-screen overflow-hidden bg-slate-950">
            {/* Global command palette — Cmd/Ctrl+K to open. See
                components/command-palette.tsx for the action list and
                two-key hotkey sequences (N F, G E, etc.). Mounted here
                so it exists on every authenticated route. */}
            <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} navPages={paletteNavPages} />
            {/* One-time post-update "What's New" popup (once per user per release). */}
            <WhatsNewModal />
            {/* Sidebar */}
            <aside
                className={cn(
                    "flex flex-col border-r border-slate-800 bg-slate-900 transition-all duration-300",
                    expanded ? "w-64" : "w-16"
                )}
                onMouseEnter={handleMouseEnter}
                onMouseLeave={handleMouseLeave}
            >
                {/* Logo/Header */}
                <div className="flex h-16 items-center justify-between px-4 border-b border-slate-800">
                    {expanded && (
                        <div className="flex items-center gap-2">
                            <img src="/redwire.png" alt="RedWire" className="h-8" />
                        </div>
                    )}
                    <Button aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
                        variant="ghost"
                        size="icon"
                        onClick={() => setCollapsed(!collapsed)}
                        className="text-slate-400 hover:text-white hover:bg-slate-800"
                        {...track('ui.sidebar.collapse')}
                    >
                        <ChevronLeft className={cn("h-5 w-5 transition-transform", collapsed && "rotate-180")} />
                    </Button>
                </div>

                {/* Navigation: Pinned, sections, Plugins, Recent (components/layout/sidebar-nav.tsx).
                    Radix wraps the content in a display:table div that grows to the widest
                    line (a long pinned title), pushing the hover pin buttons out of view;
                    forcing it to block keeps rows at the sidebar's width so labels truncate. */}
                <ScrollArea className={cn('flex-1 px-3 py-4 [&_[data-radix-scroll-area-viewport]>div]:block!', holdNav && 'invisible')}>
                    <SidebarNav
                        items={filteredNavItems}
                        sections={NAV_SECTIONS}
                        pluginItems={pluginNavItems.map(p => ({ label: p.label, path: p.path, icon: getPluginIcon(p.icon) }))}
                        pathname={pathname}
                        expanded={expanded}
                        userId={user?.id}
                    />
                </ScrollArea>

                {/* Footer: Help and What's New (unseen dot) */}
                <div className="border-t border-slate-800 px-3 py-2">
                    <SidebarFooterLinks pathname={pathname} expanded={expanded} />
                </div>

                {/* User Profile */}
                <div className="border-t border-slate-800 p-3">
                    <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                            <Button
                                variant="ghost"
                                className={cn(
                                    "w-full justify-start gap-3 hover:bg-slate-800",
                                    collapsed && "justify-center"
                                )}
                            >
                                <Avatar className="h-8 w-8">
                                    {navUserBlobUrl ? (
                                        <AvatarImage
                                            src={navUserBlobUrl}
                                            alt={user?.full_name || user?.username}
                                        />
                                    ) : null}
                                    <AvatarFallback className="bg-linear-to-br from-purple-500 to-pink-500 text-white text-xs">
                                        {getUserInitials()}
                                    </AvatarFallback>
                                </Avatar>
                                {expanded && (
                                    <div className="flex flex-1 flex-col items-start text-left">
                                        <span className="text-sm font-medium text-white">
                                            {user?.full_name || user?.username || 'User'}
                                        </span>
                                        <span className="text-xs text-slate-400">
                                            {userRoleLabel(user?.role || 'operator')}
                                        </span>
                                    </div>
                                )}
                            </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end" className="w-56">
                            <DropdownMenuLabel>My Account</DropdownMenuLabel>
                            <DropdownMenuSeparator />
                            <DropdownMenuItem asChild>
                                <Link href="/profile" className="flex w-full items-center">
                                    <User className="mr-2 h-4 w-4" />
                                    Profile
                                </Link>
                            </DropdownMenuItem>
                            <DropdownMenuItem asChild>
                                <Link href={NOTIFICATION_PREFERENCES_HREF} className="flex w-full items-center">
                                    <Bell className="mr-2 h-4 w-4" />
                                    Notification Settings
                                </Link>
                            </DropdownMenuItem>
                            <DropdownMenuItem asChild>
                                <Link href="/changelog" className="flex w-full items-center">
                                    <ScrollText className="mr-2 h-4 w-4" />
                                    What&apos;s New
                                </Link>
                            </DropdownMenuItem>
                            <DropdownMenuItem asChild>
                                <Link href="/help" className="flex w-full items-center">
                                    <BookOpen className="mr-2 h-4 w-4" />
                                    Help &amp; Guides
                                </Link>
                            </DropdownMenuItem>
                            <DropdownMenuSeparator />
                            <DropdownMenuItem onClick={logout} className="text-red-400">
                                <LogOut className="mr-2 h-4 w-4" />
                                Logout
                            </DropdownMenuItem>
                        </DropdownMenuContent>
                    </DropdownMenu>
                </div>
            </aside>

            {/* Main Content Area */}
            <div className="flex flex-1 flex-col min-w-0">
                {/* Header Bar */}
                <header className="flex h-16 items-center justify-between border-b border-slate-800 bg-slate-950 px-6">
                    <div className="flex items-center gap-4">
                        <EngagementSelector />
                    </div>
                    <div className="flex items-center gap-3">
                        <form onSubmit={handleHeaderSearch} className="flex items-center">
                            <div className="relative">
                                <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-slate-500" />
                                <Input
                                    ref={searchInputRef}
                                    value={headerSearch}
                                    onChange={(e) => setHeaderSearch(e.target.value)}
                                    placeholder="Search…"
                                    {...track('ui.global_search')}
                                    className="w-64 pl-8 pr-9 h-9 bg-slate-900/50 border-slate-800 text-sm text-white placeholder:text-slate-500 focus:border-primary/50 focus:ring-primary/20"
                                />
                                {/* Command-palette affordance (VS Code-style). Opens ⌘/Ctrl+K palette. */}
                                <button
                                    type="button"
                                    onClick={() => setPaletteOpen(true)}
                                    title="Command palette (Ctrl / ⌘ K)"
                                    {...track('ui.command_palette.open')}
                                    aria-label="Open command palette"
                                    className="absolute right-1.5 top-1/2 -translate-y-1/2 flex h-6 w-6 items-center justify-center rounded border border-slate-700 bg-slate-800/70 font-mono text-sm leading-none text-slate-400 transition-colors hover:border-slate-600 hover:text-white"
                                >
                                    {'>'}
                                </button>
                            </div>
                        </form>

                        {/* Page help */}
                        <PageHelpButton />

                        {/* Notification Bell */}
                        <Popover open={notifOpen} onOpenChange={setNotifOpen}>
                            <PopoverTrigger asChild>
                                <Button aria-label="Notifications"
                                    variant="ghost"
                                    size="icon"
                                    className="relative text-slate-400 hover:text-white hover:bg-slate-800"
                                >
                                    <Bell className="h-5 w-5" />
                                    {unreadCount > 0 && (
                                        <span className="absolute -top-0.5 -right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-bold text-white">
                                            {unreadCount > 99 ? '99+' : unreadCount}
                                        </span>
                                    )}
                                </Button>
                            </PopoverTrigger>
                            <PopoverContent
                                align="end"
                                className="w-96 p-0 bg-slate-900 border-slate-700 flex flex-col max-h-[480px]"
                                sideOffset={8}
                            >
                                <div className="flex items-center justify-between px-4 py-3 border-b border-slate-800 shrink-0">
                                    <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                                        <BellRing className="h-4 w-4" />
                                        Notifications
                                        {unreadCount > 0 && (
                                            <Badge variant="secondary" className="bg-red-500/20 text-red-400 text-xs ml-1">
                                                {unreadCount}
                                            </Badge>
                                        )}
                                    </h3>
                                    {unreadCount > 0 && (
                                        <Button
                                            variant="ghost"
                                            size="sm"
                                            className="text-xs text-slate-400 hover:text-white h-7"
                                            {...track('notification.mark_all_read')}
                                            onClick={() => markAllRead.mutate(undefined, { onError: (e) => toast.error(apiErrorMessage(e, 'Could not mark notifications read')) })}
                                        >
                                            <CheckCheck className="h-3 w-3 mr-1" />
                                            Mark all read
                                        </Button>
                                    )}
                                </div>
                                <div className="flex-1 overflow-y-auto min-h-0">
                                    {notifications.length === 0 ? (
                                        <div className="flex flex-col items-center justify-center py-8 text-slate-500">
                                            <Bell className="h-8 w-8 mb-2 opacity-50" />
                                            <p className="text-sm">No notifications yet</p>
                                        </div>
                                    ) : (
                                        <TooltipProvider delayDuration={300}>
                                        <div className="divide-y divide-slate-800/50">
                                            {notifications.map((notif) => (
                                                <Tooltip key={notif.id}>
                                                <TooltipTrigger asChild>
                                                <button
                                                    onClick={() => handleNotificationClick(notif)}
                                                    className={cn(
                                                        "w-full text-left px-4 py-3 hover:bg-slate-800/50 transition-colors flex gap-3 items-start",
                                                        !notif.is_read && "bg-slate-800/30"
                                                    )}
                                                >
                                                    {!notif.is_read ? (
                                                        <span className="h-2.5 w-2.5 rounded-full bg-primary shrink-0 mt-1.5" />
                                                    ) : (
                                                        <span className="h-2.5 w-2.5 shrink-0" />
                                                    )}
                                                    <span className="text-lg shrink-0">{getEventIcon(notif.event_type)}</span>
                                                    <div className="flex-1 min-w-0">
                                                        <TruncatedText
                                                            as="p"
                                                            text={notif.title}
                                                            side="left"
                                                            className={cn("text-sm", notif.is_read ? "text-slate-400" : "text-white font-medium")}
                                                        />
                                                        {notif.message && (
                                                            <p className="text-xs text-slate-500 truncate mt-0.5">
                                                                {notif.message}
                                                            </p>
                                                        )}
                                                        <p className="text-xs text-slate-600 mt-1">
                                                            {timeAgo(notif.created_at, 7)}
                                                        </p>
                                                    </div>
                                                    {notif.link && (
                                                        <ExternalLink className="h-3.5 w-3.5 text-slate-600 shrink-0 mt-1" />
                                                    )}
                                                </button>
                                                </TooltipTrigger>
                                                <TooltipContent side="left" align="start" className="max-w-xs">
                                                    <p className="text-sm font-medium text-white">{notif.title}</p>
                                                    {notif.message && (
                                                        <p className="mt-1 whitespace-pre-wrap text-xs text-slate-300">{notif.message}</p>
                                                    )}
                                                </TooltipContent>
                                                </Tooltip>
                                            ))}
                                        </div>
                                        </TooltipProvider>
                                    )}
                                </div>
                                <div className="border-t border-slate-800 px-4 py-2 flex items-center justify-between shrink-0">
                                    <Button
                                        variant="ghost"
                                        size="sm"
                                        className="text-[10px] text-blue-400 hover:text-blue-300 hover:bg-blue-500/10 h-6 px-2"
                                        onClick={() => { router.push('/notifications'); setNotifOpen(false); }}
                                    >
                                        See all notifications
                                    </Button>
                                    {notifications.length > 0 && (
                                        <Button
                                            variant="ghost"
                                            size="sm"
                                            className="text-[10px] text-red-400 hover:text-red-300 hover:bg-red-500/10 h-6 px-2"
                                            onClick={async () => {
                                                setNotifOpen(false);
                                                if (!await confirm({ title: 'Clear All Notifications', description: 'Delete all your notifications? This cannot be undone.', confirmLabel: 'Clear' })) return;
                                                clearAll.mutate(undefined, { onError: (e) => toast.error(apiErrorMessage(e, 'Could not clear notifications')) });
                                            }}
                                        >
                                            Clear all
                                        </Button>
                                    )}
                                </div>
                            </PopoverContent>
                        </Popover>
                    </div>
                </header>

                {/* Page Content */}
                <main className="flex-1 overflow-y-auto overflow-x-hidden">
                    {/* resetKey: the shell outlives the page, so a page that
                        crashed must not leave the error up after navigating. */}
                    <ErrorBoundary resetKey={pathname}>
                        <div className={cn('contents', holdPage && 'invisible')}>
                            {children}
                        </div>
                    </ErrorBoundary>
                </main>
            </div>
            {/* Force Password Change Modal */}
            {mustChangePassword && (
                <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/80 backdrop-blur-sm">
                    <div className="w-full max-w-md mx-4">
                        <div className="rounded-xl border border-slate-700 bg-slate-900 shadow-2xl p-8">
                            <div className="flex flex-col items-center gap-3 mb-6">
                                <div className="p-3 rounded-full bg-amber-500/10">
                                    <Lock className="h-8 w-8 text-amber-400" />
                                </div>
                                <h2 className="text-xl font-bold text-white">Password Change Required</h2>
                                <p className="text-sm text-slate-400 text-center">
                                    For security, you must change your password before continuing.
                                </p>
                            </div>

                            <form onSubmit={handleForceChangePassword} className="space-y-4">
                                <div className="space-y-2">
                                    <Label className="text-slate-300 text-sm">Current Password *</Label>
                                    <div className="relative">
                                        <Input
                                            type={fpShowCurrent ? 'text' : 'password'}
                                            value={fpCurrentPassword}
                                            onChange={e => setFpCurrentPassword(e.target.value)}
                                            required
                                            className="bg-slate-800/50 border-slate-700 text-white pr-10"
                                            placeholder="Enter current password"
                                        />
                                        <button type="button" aria-label={fpShowCurrent ? 'Hide password' : 'Show password'} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-white" onClick={() => setFpShowCurrent(!fpShowCurrent)}>
                                            {fpShowCurrent ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                                        </button>
                                    </div>
                                </div>

                                <div className="space-y-2">
                                    <Label className="text-slate-300 text-sm">New Password *</Label>
                                    <div className="relative">
                                        <Input
                                            type={fpShowNew ? 'text' : 'password'}
                                            value={fpNewPassword}
                                            onChange={e => setFpNewPassword(e.target.value)}
                                            required
                                            minLength={8}
                                            className="bg-slate-800/50 border-slate-700 text-white pr-10"
                                            placeholder="Min 8 characters"
                                        />
                                        <button type="button" aria-label={fpShowNew ? 'Hide password' : 'Show password'} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-white" onClick={() => setFpShowNew(!fpShowNew)}>
                                            {fpShowNew ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                                        </button>
                                    </div>
                                </div>

                                <div className="space-y-2">
                                    <Label className="text-slate-300 text-sm">Confirm New Password *</Label>
                                    <Input
                                        type="password"
                                        value={fpConfirmPassword}
                                        onChange={e => setFpConfirmPassword(e.target.value)}
                                        required
                                        className="bg-slate-800/50 border-slate-700 text-white"
                                        placeholder="Re-enter new password"
                                    />
                                </div>

                                {fpError && (
                                    <p className="text-sm text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-3 py-2">
                                        {fpError}
                                    </p>
                                )}

                                <Button
                                    type="submit"
                                    disabled={fpLoading || !fpCurrentPassword || !fpNewPassword || !fpConfirmPassword}
                                    className="w-full bg-amber-600 hover:bg-amber-700 text-white"
                                >
                                    {fpLoading ? (
                                        <><Spinner className="mr-2" /> Changing Password…</>
                                    ) : (
                                        'Change Password'
                                    )}
                                </Button>
                            </form>
                        </div>
                    </div>
                </div>
            )}

            <ConfirmDialog />
            <ReportJobsWatcher enabled={!!user?.id} />
        </div>
    );
}
