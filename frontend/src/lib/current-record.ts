/**
 * The record the page is showing, for the command palette's "Pin this page"
 * command and its hotkey (PIN_HOTKEY_LABEL).
 *
 * Every mounted, linkable PinButton registers its record here (detail pages,
 * detail sheets, the open note, the focused vault item, the cleanup detail
 * modal); the one mounted last wins, so a sheet or modal opened over the
 * engagement page names its own record, and closing it hands back to the
 * page's. With nothing registered the palette falls back to the nav page.
 */
import { useEffect, useRef, useSyncExternalStore } from 'react';
import type { RecordContext, RecordKind } from '@/lib/sidebar';

export interface CurrentRecord extends RecordContext {
    kind: RecordKind;
    id: string;
    label: string;
}

interface Entry { token: symbol; rec: CurrentRecord; anchor: () => Element | null }

let stack: Entry[] = [];
const listeners = new Set<() => void>();

function emit() {
    for (const l of listeners) l();
}

function subscribe(l: () => void) {
    listeners.add(l);
    return () => { listeners.delete(l); };
}

function top(): Entry | null {
    return stack.length ? stack[stack.length - 1] : null;
}

const getSnapshot = () => top()?.rec ?? null;
const getServerSnapshot = () => null;

/** The record on top (latest registered), or null. */
export function useCurrentRecord(): CurrentRecord | null {
    return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}

/** The element that registered the current record (its pin button), for the
 *  hotkey's "is a dialog over it?" check. */
export function currentRecordAnchor(): Element | null {
    return top()?.anchor() ?? null;
}

/** Register ``rec`` as the page's record while mounted (null: none). A
 *  rename updates it in place, keeping its place in the stack. */
export function useRegisterCurrentRecord(rec: CurrentRecord | null, anchor: () => Element | null = () => null) {
    const tokenRef = useRef<symbol | null>(null);
    const anchorRef = useRef(anchor);
    anchorRef.current = anchor;
    const identity = rec ? `${rec.kind}\u0000${rec.id}` : '';
    const recRef = useRef(rec);
    recRef.current = rec;

    // Push on mount (or when the record itself changes), pop on unmount.
    useEffect(() => {
        const r = recRef.current;
        if (!identity || !r) return;
        const token = Symbol(identity);
        tokenRef.current = token;
        stack = [...stack, { token, rec: r, anchor: () => anchorRef.current() }];
        emit();
        return () => {
            stack = stack.filter(e => e.token !== token);
            tokenRef.current = null;
            emit();
        };
    }, [identity]);

    // Label / engagement changes: replace in place.
    const label = rec?.label;
    const engagementId = rec?.engagementId;
    const engagementName = rec?.engagementName;
    useEffect(() => {
        const token = tokenRef.current;
        const r = recRef.current;
        if (!token || !r) return;
        stack = stack.map(e => (e.token === token ? { ...e, rec: r } : e));
        emit();
    }, [label, engagementId, engagementName]);
}

// ── The hotkey ─────────────────────────────────────────────────────────────

/** Alt+Shift+P pins / unpins the page shown. */
export const PIN_HOTKEY_LABEL = 'Alt+Shift+P';

type KeyLike = Pick<KeyboardEvent, 'altKey' | 'shiftKey' | 'ctrlKey' | 'metaKey' | 'key' | 'code'>;

/** Alt+Shift+P (by physical key: on a Mac Option+Shift+P types "∏"). */
export function isPinHotkey(e: KeyLike): boolean {
    return e.altKey && e.shiftKey && !e.ctrlKey && !e.metaKey && (e.code === 'KeyP' || e.key.toLowerCase() === 'p');
}

type TargetLike = { tagName?: string; isContentEditable?: boolean; closest?: (sel: string) => unknown } | null | undefined;

/** Focus is somewhere text goes: an input, textarea, select, or an editor
 *  (TipTap / any contenteditable). */
export function isTypingTarget(t: TargetLike): boolean {
    if (!t || typeof t !== 'object') return false;
    const tag = (t.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
    if (t.isContentEditable) return true;
    return !!t.closest?.('[contenteditable=""], [contenteditable="true"]');
}

/** Whether the hotkey stays quiet: while typing, or while a dialog is open
 *  that isn't the one showing the current record (a detail sheet or the
 *  cleanup modal registers its own record, and pinning that is fine). */
export function pinHotkeyBlocked(
    target: TargetLike,
    openDialogs: ArrayLike<{ contains: (n: never) => boolean }>,
    anchor: unknown,
): boolean {
    if (isTypingTarget(target)) return true;
    if (openDialogs.length === 0) return false;
    const topDialog = openDialogs[openDialogs.length - 1];
    return !(anchor && topDialog.contains(anchor as never));
}
