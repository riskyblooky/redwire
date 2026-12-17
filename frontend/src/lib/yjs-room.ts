'use client';

/**
 * Y.js room client shared by the Notes editor and the collaborative fields on
 * the edit pages / report builder. Speaks the Yjs sync + awareness wire
 * protocol over a raw WebSocket to the backend's binary relay
 * (/ws/yjs/note/{id}, /ws/yjs/field/{type}/{id}/{field}); CRDT merging happens
 * entirely in the clients.
 *
 * Seeding: the server sends the DB copy as `initial_content`. Alone in the
 * room → seed from it at once; peers present → give them a moment to sync
 * their (authoritative) state first, then fall back to the DB copy only if the
 * doc is still empty.
 */

import { TAB_ID } from './tab-id';
import { useCallback, useEffect, useMemo, useRef, useState, type MutableRefObject } from 'react';
import type { Editor } from '@tiptap/react';
import { Extension } from '@tiptap/core';
import { yCursorPluginKey } from '@tiptap/y-tiptap';
import * as Y from 'yjs';
import * as syncProtocol from 'y-protocols/sync';
import * as awarenessProtocol from 'y-protocols/awareness';
import * as encoding from 'lib0/encoding';
import * as decoding from 'lib0/decoding';
import { fixedCursorPlugin } from '@/lib/fixed-cursor-plugin';
import { useAuthStore } from '@/stores/auth-store';
import { createReconnectPolicy, openAuthedSocket, wsUrl } from '@/lib/ws-reconnect';

const MSG_SYNC = 0;
const MSG_AWARENESS = 1;
const SYNC_STEP1 = 0;

/** True if the state vector in a peer's sync step 1 frame has updates this
 *  doc lacks. */
export function peerIsAhead(frame: Uint8Array, ydoc: Y.Doc): boolean {
    try {
        const d = decoding.createDecoder(frame);
        decoding.readVarUint(d); // MSG_SYNC
        decoding.readVarUint(d); // step 1
        const theirs = Y.decodeStateVector(decoding.readVarUint8Array(d));
        const ours = Y.decodeStateVector(Y.encodeStateVector(ydoc));
        for (const [client, clock] of theirs) {
            if (clock > (ours.get(client) ?? 0)) return true;
        }
    } catch {
        // malformed frame: nothing to ask for
    }
    return false;
}

// Cursor colors — consistent per user via hash.
const CURSOR_COLORS = [
    '#14b8a6', '#f97316', '#a855f7', '#ef4444',
    '#3b82f6', '#22c55e', '#eab308', '#ec4899',
];

export function getCursorColor(userId: string): string {
    let hash = 0;
    for (let i = 0; i < userId.length; i++) {
        hash = ((hash << 5) - hash + userId.charCodeAt(i)) | 0;
    }
    return CURSOR_COLORS[Math.abs(hash) % CURSOR_COLORS.length];
}

/** wss URL for a relay path such as `note/<id>` or `field/finding/<id>/impact`. */
export function yjsSocketUrl(path: string): string {
    return wsUrl(`yjs/${path}`, { tab: TAB_ID });
}

/** TipTap extension drawing peers' carets from awareness. */
export function createCollabCursorExtension(awareness: awarenessProtocol.Awareness) {
    return Extension.create({
        name: 'collaborationCursor',
        addProseMirrorPlugins() {
            return [
                // fixedCursorPlugin corrects the off-by-one caret position (assoc -1 → 0).
                fixedCursorPlugin(awareness, {
                    cursorBuilder: (user) => {
                        const cursor = document.createElement('span');
                        cursor.classList.add('collaboration-cursor__caret');
                        // GHSA-82vg-f3qp-gv8v: `user.color` is peer-supplied via
                        // Y.js awareness and the backend relay forwards it byte-for-byte.
                        // Assigning to the typed CSSOM property makes the browser parse
                        // the value as a single CSS token — a multi-declaration payload
                        // like `red;position:fixed;…` is rejected and the property is
                        // left unset. Do NOT go back to setAttribute('style', …).
                        cursor.style.borderColor = user.color;
                        const wj1 = document.createTextNode('⁠');
                        const wj2 = document.createTextNode('⁠');
                        const label = document.createElement('div');
                        label.classList.add('collaboration-cursor__label');
                        label.style.backgroundColor = user.color;
                        label.textContent = user.name;
                        cursor.appendChild(wj1);
                        cursor.appendChild(label);
                        cursor.appendChild(wj2);
                        return cursor;
                    },
                }),
            ];
        },
    });
}

/** A server request to persist the doc (utils/yjs_server.py `_request_save`). */
export interface YjsRequestSave {
    type: 'request_save';
    note_id: string;
}

/** The JSON (text) frames a Y.js relay socket sends (routers/websocket.py `_serve_yjs_room`). */
export type YjsServerMessage =
    | { type: 'initial_content'; content: string; peers: number; can_edit: boolean; note_id?: string }
    | { type: 'access_changed'; can_edit: boolean }
    | { type: 'access_revoked' }
    | YjsRequestSave
    | { type: 'content_saved'; ok: boolean }
    | { type: 'peer_disconnected'; client_id: number };

/** y-protocols awareness 'update' / 'change' event payload. */
interface AwarenessChange {
    added: number[];
    updated: number[];
    removed: number[];
}

export type YjsConnectionStatus = 'connecting' | 'connected' | 'disconnected';

interface UseYjsRoomOptions {
    /** Relay path (see yjsSocketUrl); null disables the room. */
    path: string | null;
    editorRef: MutableRefObject<Editor | null>;
    /** Apply the DB copy to an empty doc. */
    seed: (editor: Editor, content: string) => void;
    /** Server asked for the doc's content (notes' debounced persistence). */
    onRequestSave?: (data: YjsRequestSave) => void;
    /** Record-field auto-save: returns the doc's Markdown. When set,
     *  `scheduleSave()` sends it (`save_content`) after a pause in typing,
     *  again after a reconnect, and on close / page hide. */
    autosave?: () => string;
}

/** Auto-save progress of a record field (see `autosave`). */
export type FieldSaveState = 'idle' | 'pending' | 'saving' | 'saved' | 'error';

// Quiet time after the author's last keystroke before the field is sent.
const AUTOSAVE_DEBOUNCE_MS = 1_200;
// After a reconnect, let the peer sync land before sending our copy, so a
// stale offline doc doesn't overwrite text others saved meanwhile.
const AUTOSAVE_RECONNECT_MS = 1_500;

/**
 * Creates the Y.Doc + awareness (stable for the component's lifetime; remount
 * with a new key to switch rooms) and keeps them synced with the room.
 */
export function useYjsRoom({ path, editorRef, seed, onRequestSave, autosave }: UseYjsRoomOptions) {
    const currentUser = useAuthStore((s) => s.user);
    const [status, setStatus] = useState<YjsConnectionStatus>('connecting');
    // True once the server's document state has been applied — used to keep the
    // loading overlay up until the content is actually present, not just the
    // WebSocket open.
    const [hasSynced, setHasSynced] = useState(false);
    // Where the doc's real content came from, once it has some: seeded from
    // the server's DB copy ('db') or synced from a peer ('peer'). Unlike
    // hasSynced there's no timeout fallback — until this is set the doc may
    // be a placeholder, and anything read from it must not be persisted.
    const [contentSource, setContentSource] = useState<'db' | 'peer' | null>(null);
    const [peerCount, setPeerCount] = useState(0);
    const [socket, setSocket] = useState<WebSocket | null>(null);

    const ydoc = useMemo(() => new Y.Doc(), []);
    const awareness = useMemo(() => new awarenessProtocol.Awareness(ydoc), [ydoc]);
    const userColor = useMemo(() => getCursorColor(currentUser?.id || 'anon'), [currentUser?.id]);
    // The room effect depends on these primitives, not the user object: the
    // auth store hands out a new object on every profile refetch, and each
    // one used to tear the socket down and rejoin the room.
    const userId = currentUser?.id;
    const displayName = currentUser?.full_name || currentUser?.username || 'Anonymous';
    const displayNameRef = useRef(displayName);
    displayNameRef.current = displayName;
    const socketUrl = useMemo(() => (path ? yjsSocketUrl(path) : ''), [path]);

    // Latest callbacks without re-running the connection effect.
    const seedRef = useLatest(seed);
    const onRequestSaveRef = useLatest(onRequestSave);

    // ── Record-field auto-save ──
    const autosaveRef = useLatest(autosave);
    const [saveState, setSaveState] = useState<FieldSaveState>('idle');
    // The server's verdict on this user's rights in the room, which can change
    // mid-session (it re-checks access; see routers/websocket.py
    // _serve_yjs_room): null until known, false once edit is taken away.
    // `revoked` = view access was removed and the server closed the room.
    const [serverCanEdit, setServerCanEdit] = useState<boolean | null>(null);
    const [revoked, setRevoked] = useState(false);
    const socketRef = useRef<WebSocket | null>(null);
    const savePending = useRef(false);
    const saveTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
    const contentSourceRef = useLatest(contentSource);
    // The doc's Markdown as last loaded or sent. Only a difference is sent:
    // editor housekeeping on load can fire "local" updates that change
    // nothing, and those mustn't count as edits (or show "Saved").
    const lastSent = useRef<string | null>(null);
    const hasSaved = useRef(false);
    const flushSave = useCallback(() => {
        clearTimeout(saveTimer.current);
        const get = autosaveRef.current;
        const ws = socketRef.current;
        // Not open → stays pending; onopen retries. No content source yet →
        // the doc may be a placeholder: stays pending until it's known.
        if (!savePending.current || !get || !ws || ws.readyState !== WebSocket.OPEN) return;
        if (contentSourceRef.current === null) return;
        savePending.current = false;
        const content = get();
        if (content === lastSent.current) {
            setSaveState(hasSaved.current ? 'saved' : 'idle');
            return;
        }
        try {
            ws.send(JSON.stringify({ type: 'save_content', content }));
            lastSent.current = content;
            hasSaved.current = true;
            setSaveState('saving');
        } catch {
            savePending.current = true;
        }
    }, [autosaveRef, contentSourceRef]);
    const scheduleSave = useCallback((delay = AUTOSAVE_DEBOUNCE_MS) => {
        const get = autosaveRef.current;
        if (!get) return;
        if (!savePending.current && lastSent.current !== null && get() === lastSent.current) return;
        savePending.current = true;
        setSaveState('pending');
        clearTimeout(saveTimer.current);
        saveTimer.current = setTimeout(flushSave, delay);
    }, [autosaveRef, flushSave]);
    const flushSaveRef = useLatest(flushSave);
    // Baseline once the doc holds real content (DB seed or peer sync).
    useEffect(() => {
        if (contentSource && lastSent.current === null) lastSent.current = autosaveRef.current?.() ?? null;
        if (contentSource && savePending.current) flushSave();
    }, [contentSource, autosaveRef, flushSave]);

    useEffect(() => {
        if (typeof window === 'undefined' || !socketUrl || !userId) return;
        const token = localStorage.getItem('access_token');
        if (!token) return;

        let ws: WebSocket;
        let isCleaningUp = false;
        let initialContentPending: string | null = null;
        let initialContentTimer: ReturnType<typeof setTimeout> | undefined;
        // Belt-and-suspenders: guarantees the loading overlay is dismissed even
        // if neither a peer sync nor an initial_content frame ever arrives.
        let readyFallbackTimer: ReturnType<typeof setTimeout> | undefined;
        let current: WebSocket | null = null;
        // A read-only client's own writes never reach peers (the server drops
        // them), so its DB seed is local-only. Once an editor's content
        // arrives it's dropped first, or the viewer would show both copies.
        let viewerSeeded = false;

        const rebuildCursors = () => {
            const ed = editorRef.current;
            if (ed?.view) {
                try {
                    ed.view.dispatch(ed.view.state.tr.setMeta(yCursorPluginKey, { awarenessUpdated: true }));
                } catch { /* editor might be destroyed */ }
            }
        };

        const awarenessChangeHandler = () => {
            let others = 0;
            awareness.getStates().forEach((_state, clientID) => {
                if (clientID !== ydoc.clientID) others++;
            });
            setPeerCount(others);
        };
        awareness.on('change', awarenessChangeHandler);

        // setLocalState (not setLocalStateField): after cleanup calls
        // removeAwarenessStates() the local state is null, and
        // setLocalStateField silently does nothing when state is null.
        awareness.setLocalState({
            user: {
                name: displayNameRef.current,
                color: userColor,
            },
        });

        const sendBinary = (msg: Uint8Array) => {
            if (current?.readyState === WebSocket.OPEN) current.send(msg);
        };

        const docUpdateHandler = (update: Uint8Array, origin: unknown) => {
            if (origin === 'remote') return; // Don't echo remote updates
            const encoder = encoding.createEncoder();
            encoding.writeVarUint(encoder, MSG_SYNC);
            syncProtocol.writeUpdate(encoder, update);
            sendBinary(encoding.toUint8Array(encoder));
        };
        ydoc.on('update', docUpdateHandler);

        const awarenessUpdateHandler = ({ added, updated, removed }: AwarenessChange) => {
            const changed = [...added, ...updated, ...removed];
            const encoder = encoding.createEncoder();
            encoding.writeVarUint(encoder, MSG_AWARENESS);
            encoding.writeVarUint8Array(encoder, awarenessProtocol.encodeAwarenessUpdate(awareness, changed));
            sendBinary(encoding.toUint8Array(encoder));
        };
        awareness.on('update', awarenessUpdateHandler);

        const connect = async () => {
            if (isCleaningUp) return;
            const opened = await openAuthedSocket(socketUrl, { isCancelled: () => isCleaningUp, binaryType: 'arraybuffer' });
            if (!opened) return;
            setStatus('connecting');
            ws = opened;
            current = ws;
            socketRef.current = ws;
            setSocket(ws);

            ws.onopen = () => {
                if (isCleaningUp) { ws.close(); return; }
                setStatus('connected');
                clearTimeout(readyFallbackTimer);
                readyFallbackTimer = setTimeout(() => setHasSynced(true), 2_000);

                // The auth frame already went (openAuthedSocket's open listener).
                // Our Y.js clientID, so the server can tell peers to drop our
                // cursor when we disconnect.
                ws.send(JSON.stringify({ type: 'register_client_id', client_id: ydoc.clientID }));

                // Sync step 1: our state vector → peers reply with what we're missing.
                const encoder = encoding.createEncoder();
                encoding.writeVarUint(encoder, MSG_SYNC);
                syncProtocol.writeSyncStep1(encoder, ydoc);
                sendBinary(encoding.toUint8Array(encoder));

                const aw = encoding.createEncoder();
                encoding.writeVarUint(aw, MSG_AWARENESS);
                encoding.writeVarUint8Array(aw, awarenessProtocol.encodeAwarenessUpdate(awareness, [ydoc.clientID]));
                sendBinary(encoding.toUint8Array(aw));

                if (savePending.current) {
                    clearTimeout(saveTimer.current);
                    saveTimer.current = setTimeout(() => flushSaveRef.current(), AUTOSAVE_RECONNECT_MS);
                }
            };

            ws.onmessage = (event) => {
                reconnect.onMessage();
                if (typeof event.data === 'string') {
                    let data: YjsServerMessage;
                    try { data = JSON.parse(event.data) as YjsServerMessage; } catch { return; }

                    if (data.type === 'initial_content') {
                        // Store it; only apply if no peer sync fills the doc.
                        initialContentPending = data.content || '';
                        const canEdit = data.can_edit !== false;
                        setServerCanEdit(canEdit);
                        const seedFromDb = () => {
                            const ed = editorRef.current;
                            if (!ed) {
                                // Editor not mounted yet — retry shortly rather
                                // than dropping the pending DB content.
                                clearTimeout(initialContentTimer);
                                initialContentTimer = setTimeout(seedFromDb, 50);
                                return;
                            }
                            if (ydoc.getXmlFragment('default').length === 0) {
                                if (initialContentPending) {
                                    seedRef.current(ed, initialContentPending);
                                    viewerSeeded = !canEdit;
                                }
                                setContentSource((s) => s ?? 'db');
                            } else {
                                setContentSource((s) => s ?? 'peer');
                            }
                            initialContentPending = null;
                            setHasSynced(true);   // DB baseline settled — reveal the editor
                        };
                        clearTimeout(initialContentTimer);
                        if ((data.peers ?? 0) <= 0) {
                            // Alone — nobody holds a newer Y.js doc, seed at once.
                            seedFromDb();
                        } else {
                            // A peer is here — let them sync first so we don't double-seed.
                            initialContentTimer = setTimeout(seedFromDb, 300);
                        }
                    } else if (data.type === 'access_changed') {
                        setServerCanEdit(data.can_edit !== false);
                        if (data.can_edit === false) {
                            clearTimeout(saveTimer.current);
                            savePending.current = false;
                        }
                    } else if (data.type === 'access_revoked') {
                        // Don't reconnect: the next connect would be refused too.
                        isCleaningUp = true;
                        clearTimeout(saveTimer.current);
                        savePending.current = false;
                        setRevoked(true);
                        setServerCanEdit(false);
                        setStatus('disconnected');
                    } else if (data.type === 'request_save') {
                        // Never answer from a placeholder doc: it'd be saved over the note.
                        if (contentSourceRef.current !== null) onRequestSaveRef.current?.(data);
                    } else if (data.type === 'content_saved') {
                        setSaveState(savePending.current ? 'pending' : data.ok ? 'saved' : 'error');
                    } else if (data.type === 'peer_disconnected') {
                        const clientId = data.client_id;
                        if (clientId != null && clientId !== ydoc.clientID) {
                            awarenessProtocol.removeAwarenessStates(awareness, [clientId], 'peer_disconnect');
                            awareness.getStates().delete(clientId);
                            rebuildCursors();
                        }
                    }
                    return;
                }

                const bytes = new Uint8Array(event.data as ArrayBuffer);
                if (bytes.length < 1) return;
                const decoder = decoding.createDecoder(bytes);
                switch (decoding.readVarUint(decoder)) {
                    case MSG_SYNC: {
                        if (viewerSeeded && bytes.length > 1 && bytes[1] !== SYNC_STEP1) {
                            viewerSeeded = false;
                            const fragment = ydoc.getXmlFragment('default');
                            // 'remote' origin: not echoed (the server would drop it anyway).
                            ydoc.transact(() => fragment.delete(0, fragment.length), 'remote');
                        }
                        const reply = encoding.createEncoder();
                        encoding.writeVarUint(reply, MSG_SYNC);
                        syncProtocol.readSyncMessage(decoder, reply, ydoc, 'remote');
                        setHasSynced(true);
                        if (encoding.length(reply) > 1) sendBinary(encoding.toUint8Array(reply));
                        // The server sends a step-2 reply only to whoever asked,
                        // so a joiner's edits made while it was offline reach us
                        // only if we ask too: its state vector shows them.
                        if (bytes[1] === SYNC_STEP1 && peerIsAhead(bytes, ydoc)) {
                            const ask = encoding.createEncoder();
                            encoding.writeVarUint(ask, MSG_SYNC);
                            syncProtocol.writeSyncStep1(ask, ydoc);
                            sendBinary(encoding.toUint8Array(ask));
                        }
                        // Peer state arrived — cancel the DB-seed fallback.
                        if (ydoc.getXmlFragment('default').length > 0 && initialContentPending !== null) {
                            clearTimeout(initialContentTimer);
                            initialContentPending = null;
                            setContentSource((s) => s ?? 'peer');
                        }
                        break;
                    }
                    case MSG_AWARENESS:
                        awarenessProtocol.applyAwarenessUpdate(awareness, decoding.readVarUint8Array(decoder), 'remote');
                        break;
                }
            };

            ws.onclose = (event) => {
                if (isCleaningUp) return;
                setStatus('disconnected');
                current = null;
                setSocket(null);
                reconnect.onClose(event.code);
            };
            ws.onerror = () => { ws.close(); };
        };

        const reconnect = createReconnectPolicy(() => { connect(); });
        connect();

        // Aggressive stale-awareness cleanup: y-protocols' default timeout is
        // 30s, too slow for cursor removal. An idle peer renews its state every
        // 15-18s (outdatedTimeout / 2, checked every 3s), so the threshold must
        // clear that or idle collaborators flicker out and back in. Evict peers
        // silent for 25s.
        const STALE_THRESHOLD = 25_000;
        const peerLastSeen = new Map<number, number>();
        const trackPeerActivity = ({ added, updated, removed }: AwarenessChange) => {
            const now = Date.now();
            for (const id of [...(added || []), ...(updated || [])]) {
                if (id !== ydoc.clientID) peerLastSeen.set(id, now);
            }
            for (const id of (removed || [])) peerLastSeen.delete(id);
        };
        // 'update', not 'change': a renewal with unchanged state is only an
        // 'update', and it's the proof of life an idle peer sends.
        awareness.on('update', trackPeerActivity);
        const staleCleanupInterval = setInterval(() => {
            const now = Date.now();
            const states = awareness.getStates();
            const stale: number[] = [];
            states.forEach((_s, clientID) => {
                if (clientID === ydoc.clientID) return;
                const lastSeen = peerLastSeen.get(clientID);
                if ((lastSeen ? now - lastSeen : Infinity) > STALE_THRESHOLD) stale.push(clientID);
            });
            if (stale.length > 0) {
                awarenessProtocol.removeAwarenessStates(awareness, stale, 'timeout');
                for (const id of stale) {
                    peerLastSeen.delete(id);
                    states.delete(id);
                }
                // Dispatch directly — awareness.emit doesn't reliably trigger
                // ProseMirror's plugin apply.
                rebuildCursors();
            }
        }, 5_000);

        // Closing the tab skips React cleanup — send what's pending now.
        const onPageHide = () => flushSaveRef.current();
        window.addEventListener('pagehide', onPageHide);

        return () => {
            // 0. Send any unsaved field text while the socket is still open
            //    (close() delivers queued frames before the close handshake).
            //    Reads the ref at cleanup on purpose: the latest flush wins.
            // eslint-disable-next-line react-hooks/exhaustive-deps
            flushSaveRef.current();
            window.removeEventListener('pagehide', onPageHide);
            isCleaningUp = true;
            clearTimeout(initialContentTimer);
            clearTimeout(readyFallbackTimer);
            reconnect.dispose();
            clearInterval(staleCleanupInterval);
            awareness.off('update', trackPeerActivity);
            // 1. Remove our awareness state FIRST — while the update handler
            //    is still attached so it can broadcast the removal to peers.
            awarenessProtocol.removeAwarenessStates(awareness, [ydoc.clientID], 'local');
            // 2. Now remove handlers (no more updates to send).
            ydoc.off('update', docUpdateHandler);
            awareness.off('update', awarenessUpdateHandler);
            awareness.off('change', awarenessChangeHandler);
            // 3. Close the WebSocket last.
            current?.close();
            current = null;
            setSocket(null);
        };
    }, [socketUrl, userId, ydoc, awareness, userColor, editorRef, seedRef, onRequestSaveRef, flushSaveRef, contentSourceRef]);

    // A renamed user updates their cursor label in place, without rejoining.
    useEffect(() => {
        const state = awareness.getLocalState() as { user?: { name?: string } } | null;
        if (state?.user && state.user.name !== displayName) {
            awareness.setLocalStateField('user', { ...state.user, name: displayName });
        }
    }, [awareness, displayName]);

    // Y.Doc + awareness live as long as the component.
    useEffect(() => () => {
        awareness.destroy();
        ydoc.destroy();
    }, [ydoc, awareness]);

    return { ydoc, awareness, status, hasSynced, contentSource, peerCount, socket, saveState, scheduleSave, serverCanEdit, revoked };
}

function useLatest<T>(value: T): MutableRefObject<T> {
    const [ref] = useState(() => ({ current: value }));
    ref.current = value;
    return ref;
}
