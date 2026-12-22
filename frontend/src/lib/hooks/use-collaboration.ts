import { useCallback, useEffect, useRef, useState } from 'react';
import { useQueryClient, type QueryKey } from '@tanstack/react-query';
import { useAuthStore } from '@/stores/auth-store';
import { createReconnectPolicy, openAuthedSocket, wsUrl } from '@/lib/ws-reconnect';

/** The notification pushed on a user's own channel (utils.collaboration.create_notification). */
export interface LiveNotification {
    id: string;
    event_type: string;
    title: string;
    message: string | null;
    link: string | null;
    created_at: string;
}

/**
 * Fields every server nudge (utils.collaboration.broadcast_live) carries:
 * the acting user, or nulls for a system event.
 */
interface LiveNudge<T extends string> {
    type: T;
    actor_id: string | null;
    actor_username: string | null;
}

/** An audit entry, broadcast by utils.collaboration.create_activity_log. */
export interface ActivityLogEvent {
    type: 'activity_log';
    action: string;
    resource_type: string;
    resource_id: string;
    user_id: string;
    engagement_id: string;
}

/** Presence changes; the server adds the channel's full `active_users` list. */
export type PresenceUpdateEvent = {
    type: 'presence_update';
    active_users?: PresenceUser[];
} & (
    | { action: 'joined' | 'identified'; user: PresenceUser }
    | { action: 'left'; user_id: string }
);

/**
 * A WebSocket event on a presence channel (routers/websocket.py,
 * utils/collaboration.py). Discriminated on `type`.
 */
export type LiveMessage =
    | ActivityLogEvent
    | { type: 'notification'; notification: LiveNotification }
    | PresenceUpdateEvent
    | { type: 'cursor_update'; user_id: string; position: CursorPosition }
    | { type: 'access_revoked' }
    | (LiveNudge<'record_updated'> & { resource_type: string; resource_id: string; field: string })
    | (LiveNudge<'note_created' | 'note_updated' | 'note_deleted'> & { note_id: string })
    | (LiveNudge<'discussion_updated'> & { action: string; thread_id: string })
    | (LiveNudge<'graph_layout_saved'> & { layout_id: string; layout_name: string; is_active?: boolean })
    | (LiveNudge<'graph_layout_activated'> & { layout_id: string; layout_name: string })
    | (LiveNudge<'graph_layout_deleted'> & { layout_id: string; was_active: boolean })
    | (LiveNudge<'graph_layout_pinned'> & { pinned_by: string })
    | (LiveNudge<'graph_layout_unpinned'> & { unpinned_by: string })
    | LiveNudge<'graph_attacker_changed' | 'chain_links_changed' | 'infra_updated' | 'intel_updated'>
    /** A render job of yours moved on (user channel; utils/reports/jobs.py). */
    | (LiveNudge<'report_job_updated'> & { job_id: string; state: string; engagement_id: string });

/** The `type` of every LiveMessage. */
export type LiveMessageType = LiveMessage['type'];

export interface PresenceUser {
    id: string;
    username?: string;
    full_name?: string;
    profile_photo?: string;
    role?: string;
    color?: string; // assigned color for cursor/avatar
    /** 'edit' = user is on the edit page; 'view' or absent = read-only.
     *  Used by edit pages to soft-lock when another user is editing. */
    mode?: 'edit' | 'view';
}

export interface CursorPosition {
    x: number;
    y: number;
}

/** Channels the presence socket serves (routers/websocket.py). The library
 *  types (templates, runbooks, report layouts / themes) carry presence only. */
export type PresenceResourceType =
    | 'finding' | 'engagement' | 'report' | 'testcase' | 'asset' | 'evidence' | 'dashboard' | 'user' | 'note'
    | LibraryPresenceType;
export type LibraryPresenceType =
    | 'finding_template' | 'testcase_template' | 'runbook' | 'report_layout_template' | 'report_theme';

interface UseCollaborationOptions {
    resourceType: PresenceResourceType;
    resourceId: string;
    enabled?: boolean;
    onMessage?: (data: LiveMessage) => void;
    /** Tag this connection's intent. Defaults to 'view'. Edit pages
     *  pass 'edit' so others can detect concurrent edits. */
    mode?: 'edit' | 'view';
}

// ── One socket per channel ───────────────────────────────────────────
//
// Every useCollaboration call on the same (user, resourceType, resourceId)
// shares one presence socket. A page often subscribes to its channel from
// more than one component (a sheet's header and body, the notes tab's list
// and editor, the layout and a page on 'user'); separate sockets cost a
// server connection each, and closing either sent a "left" for the user
// while the other was still open. The channel's mode is 'edit' if any
// subscriber is an editor, re-sent when that changes. The socket closes a
// moment after its last subscriber leaves, so a remount reuses it.

interface ChannelState {
    activeUsers: PresenceUser[];
    cursors: Record<string, CursorPosition>;
    isConnected: boolean;
}

const EMPTY_STATE: ChannelState = { activeUsers: [], cursors: {}, isConnected: false };

interface Subscriber {
    mode: 'edit' | 'view';
    onMessage: (data: LiveMessage) => void;
    onState: (state: ChannelState) => void;
}

interface Channel {
    key: string;
    resourceType: string;
    resourceId: string;
    subs: Set<Subscriber>;
    ws: WebSocket | null;
    state: ChannelState;
    sentMode: 'edit' | 'view' | null;
    closed: boolean;
    closeTimer: ReturnType<typeof setTimeout> | null;
    userClearTimer: ReturnType<typeof setTimeout> | null;
    reconnect: ReturnType<typeof createReconnectPolicy> | null;
}

const CLOSE_GRACE_MS = 1000;
const channels = new Map<string, Channel>();

function channelMode(ch: Channel): 'edit' | 'view' {
    for (const s of ch.subs) if (s.mode === 'edit') return 'edit';
    return 'view';
}

function setChannelState(ch: Channel, patch: Partial<ChannelState>) {
    ch.state = { ...ch.state, ...patch };
    for (const s of ch.subs) s.onState(ch.state);
}

function identify(ch: Channel) {
    const user = useAuthStore.getState().user;
    // WebSocket.OPEN = 1 (numeric to stay SSR-safe)
    if (!ch.ws || ch.ws.readyState !== 1 || !user) return;
    const mode = channelMode(ch);
    if (ch.sentMode === mode) return;
    ch.sentMode = mode;
    ch.ws.send(JSON.stringify({
        type: 'identify',
        user: {
            id: user.id,
            username: user.username,
            full_name: user.full_name,
            profile_photo: user.profile_photo,
            role: user.role,
            mode,
        },
    }));
}

function handleMessage(ch: Channel, data: LiveMessage) {
    for (const s of ch.subs) s.onMessage(data);
    if (data.type === 'presence_update') {
        if (data.active_users) {
            setChannelState(ch, { activeUsers: data.active_users });
        } else if (data.action === 'joined' || data.action === 'identified') {
            const prev = ch.state.activeUsers;
            const i = prev.findIndex(u => u.id === data.user.id);
            const next = i > -1
                ? prev.map((u, j) => (j === i ? { ...u, ...data.user } : u))
                : [...prev, data.user];
            setChannelState(ch, { activeUsers: next });
        } else if (data.action === 'left') {
            const cursors = { ...ch.state.cursors };
            delete cursors[data.user_id];
            setChannelState(ch, {
                activeUsers: ch.state.activeUsers.filter(u => u.id !== data.user_id),
                cursors,
            });
        }
    } else if (data.type === 'cursor_update') {
        setChannelState(ch, { cursors: { ...ch.state.cursors, [data.user_id]: data.position } });
    }
}

async function connect(ch: Channel) {
    if (ch.closed) return;
    const ws = await openAuthedSocket(wsUrl(`${ch.resourceType}/${ch.resourceId}`), { isCancelled: () => ch.closed });
    if (!ws) return;
    ch.ws = ws;
    ch.sentMode = null;

    ws.onopen = () => {
        if (ch.closed) { ws.close(); return; }
        if (ch.userClearTimer) clearTimeout(ch.userClearTimer);
        setChannelState(ch, { isConnected: true });
        identify(ch);
    };

    ws.onmessage = (event) => {
        ch.reconnect?.onMessage();
        let data: LiveMessage;
        try { data = JSON.parse(event.data) as LiveMessage; } catch (e) { console.error('WS parse error', e); return; }
        handleMessage(ch, data);
    };

    ws.onclose = (event) => {
        if (ch.closed) return;
        ch.ws = null;
        setChannelState(ch, { isConnected: false });
        // Debounce the presence clear so a brief reconnect doesn't make
        // the "who's watching" indicator flicker.
        if (ch.userClearTimer) clearTimeout(ch.userClearTimer);
        ch.userClearTimer = setTimeout(() => setChannelState(ch, { activeUsers: [] }), 5000);
        ch.reconnect?.onClose(event.code);
    };

    // Errors are followed by close, which handles reconnection.
    ws.onerror = () => {};
}

function shutdown(ch: Channel) {
    ch.closed = true;
    channels.delete(ch.key);
    ch.reconnect?.dispose();
    if (ch.userClearTimer) clearTimeout(ch.userClearTimer);
    ch.ws?.close();
    ch.ws = null;
}

function subscribe(key: string, resourceType: string, resourceId: string, sub: Subscriber): Channel {
    let ch = channels.get(key);
    if (!ch) {
        const created: Channel = {
            key, resourceType, resourceId, subs: new Set(), ws: null, state: EMPTY_STATE,
            sentMode: null, closed: false, closeTimer: null, userClearTimer: null, reconnect: null,
        };
        created.reconnect = createReconnectPolicy(() => { connect(created); });
        channels.set(key, created);
        connect(created);
        ch = created;
    }
    if (ch.closeTimer) { clearTimeout(ch.closeTimer); ch.closeTimer = null; }
    ch.subs.add(sub);
    sub.onState(ch.state);
    identify(ch);
    return ch;
}

function unsubscribe(ch: Channel, sub: Subscriber) {
    ch.subs.delete(sub);
    if (ch.subs.size > 0) { identify(ch); return; }
    const target = ch;
    ch.closeTimer = setTimeout(() => { if (target.subs.size === 0) shutdown(target); }, CLOSE_GRACE_MS);
}

export function useCollaboration({ resourceType, resourceId, enabled = true, onMessage, mode = 'view' }: UseCollaborationOptions) {
    const { isAuthenticated, user: currentUser } = useAuthStore();
    const [state, setState] = useState<ChannelState>(EMPTY_STATE);
    const channelRef = useRef<Channel | null>(null);

    // Store callback in ref to avoid resubscribing when callback changes
    const onMessageRef = useRef(onMessage);
    useEffect(() => {
        onMessageRef.current = onMessage;
    }, [onMessage]);

    useEffect(() => {
        if (typeof window === 'undefined' || !window.WebSocket) return;
        if (!enabled || !isAuthenticated || !resourceId) return;
        if (!localStorage.getItem('access_token')) return;

        const sub: Subscriber = {
            mode,
            onMessage: (data) => onMessageRef.current?.(data),
            onState: setState,
        };
        const ch = subscribe(`${currentUser?.id ?? ''}|${resourceType}|${resourceId}`, resourceType, resourceId, sub);
        channelRef.current = ch;
        return () => {
            unsubscribe(ch, sub);
            channelRef.current = null;
            setState(EMPTY_STATE);
        };
    }, [isAuthenticated, resourceType, resourceId, enabled, currentUser?.id, mode]);

    const lastCursorSentRef = useRef<number>(0);
    const sendCursorMove = (x: number, y: number) => {
        const now = Date.now();
        if (now - lastCursorSentRef.current < 100) return;
        const ws = channelRef.current?.ws;
        if (ws?.readyState === 1) {
            ws.send(JSON.stringify({ type: 'cursor_move', position: { x, y } }));
            lastCursorSentRef.current = now;
        }
    };

    return {
        activeUsers: state.activeUsers,
        cursors: state.cursors,
        isConnected: state.isConnected,
        sendCursorMove,
    };
}


/** The users in `activeUsers` editing (presence mode 'edit'), not counting
 *  the current user's own other tabs. */
export function otherEditorsOf(activeUsers: PresenceUser[], currentUserId: string | undefined): PresenceUser[] {
    return activeUsers.filter(u => u.mode === 'edit' && u.id !== currentUserId);
}

/**
 * Edit presence for a page without live co-editing (template / runbook /
 * layout / theme editors, a test case's result while it's being recorded):
 * joins the record's channel tagged 'edit' while `editing`, and returns the
 * other users editing it — for `<EditLockBanner>`.
 */
export function useEditPresence(resourceType: PresenceResourceType, resourceId: string | undefined,
    { enabled = true, editing = true }: { enabled?: boolean; editing?: boolean } = {}) {
    const currentUserId = useAuthStore(s => s.user?.id);
    const { activeUsers } = useCollaboration({
        resourceType, resourceId: resourceId ?? '', enabled: enabled && !!resourceId,
        mode: editing ? 'edit' : 'view',
    });
    return otherEditorsOf(activeUsers, currentUserId);
}

/**
 * onMessage handler for a record's presence channel (useCollaboration on
 * finding / testcase / asset): refetch the record when one of its fields is
 * saved live (`record_updated`, sent on every live save by the server), so
 * a page showing the field — but not editing it — keeps up with someone
 * typing on the edit page or in another inline editor. Debounced: a typist
 * saves about once a second.
 */
export function useRecordUpdatedRefresh(queryKey: readonly unknown[]) {
    const queryClient = useQueryClient();
    const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
    const keyRef = useRef(queryKey);
    keyRef.current = queryKey;
    useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
    return useCallback((data: LiveMessage) => {
        if (data?.type !== 'record_updated') return;
        if (timer.current) clearTimeout(timer.current);
        timer.current = setTimeout(() => queryClient.invalidateQueries({ queryKey: keyRef.current }), 600);
    }, [queryClient]);
}

/**
 * Refetch queries when a matching change lands on the activity firehose
 * (dashboard/global `activity_log` events). `types` limits it to those
 * resource types (lower-case), `id` to one record; with neither, any
 * logged change refreshes `keys`. `events` also matches plain live nudges
 * by message type (`infra_updated`, `intel_updated`) for global resources
 * that don't write the engagement activity log.
 */
export function useLiveInvalidate({ types, id, keys, events, enabled = true }: {
    types?: readonly string[];
    id?: string | null;
    keys: readonly QueryKey[];
    events?: readonly string[];
    enabled?: boolean;
}) {
    const queryClient = useQueryClient();
    const rule = useRef({ types, id, keys, events });
    rule.current = { types, id, keys, events };
    const onMessage = useCallback((data: LiveMessage) => {
        const { types: t, id: rid, keys: k, events: ev } = rule.current;
        const refresh = () => k.forEach(queryKey => queryClient.invalidateQueries({ queryKey }));
        if (ev && ev.includes(String(data?.type))) return refresh();
        if (data?.type !== 'activity_log') return;
        if (ev && !t) return;
        if (t && !t.includes(String(data.resource_type || '').toLowerCase())) return;
        if (rid && data.resource_id !== rid) return;
        refresh();
    }, [queryClient]);
    useCollaboration({ resourceType: 'dashboard', resourceId: 'global', enabled, onMessage });
}
