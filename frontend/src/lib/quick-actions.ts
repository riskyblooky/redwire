/**
 * The dashboard header's quick actions: the create flows a user can pin
 * there (up to three; Finding + Asset until they choose). The ids match the
 * backend's allow-list (schemas/ui_preferences.py QuickActionId; a backend
 * test reads QUICK_ACTION_IDS below, so keep it a one-line literal).
 *
 * Each action is shown only to holders of its create permission. Three kinds:
 * - ``page``: a create page that has its own engagement picker; the
 *   dashboard's scoped engagement is passed (and locked) when there is one.
 * - ``tab``: a dialog on an engagement tab (``?create=1`` opens it); needs an
 *   engagement: the scoped one, or one the user picks.
 * - ``global``: needs no engagement (a global permission).
 */
import type { LucideIcon } from 'lucide-react';
import { Briefcase, Bug, CheckSquare, FileImage, KeyRound, Server, StickyNote, Trash2 } from 'lucide-react';

export const QUICK_ACTION_IDS = ['finding', 'asset', 'testcase', 'engagement', 'note', 'vault', 'evidence', 'cleanup'] as const;
export type QuickActionId = typeof QUICK_ACTION_IDS[number];

export const MAX_QUICK_ACTIONS = 3;
export const DEFAULT_QUICK_ACTIONS: QuickActionId[] = ['finding', 'asset'];

export type QuickActionKind = 'page' | 'tab' | 'global';

export interface QuickActionDef {
    id: QuickActionId;
    label: string;
    icon: LucideIcon;
    /** Engagement permission for page / tab actions; global for ``global``. */
    permission: string;
    kind: QuickActionKind;
    /** Icon tint (Tailwind text class). */
    tone: string;
    /** page: the create page. tab: the engagement tab whose dialog opens. global: the page. */
    target: string;
}

export const QUICK_ACTIONS: Record<QuickActionId, QuickActionDef> = {
    finding: { id: 'finding', label: 'Finding', icon: Bug, permission: 'finding_create', kind: 'page', tone: 'text-red-400', target: '/findings/new' },
    asset: { id: 'asset', label: 'Asset', icon: Server, permission: 'asset_create', kind: 'page', tone: 'text-cyan-400', target: '/assets/new' },
    testcase: { id: 'testcase', label: 'Test Case', icon: CheckSquare, permission: 'testcase_create', kind: 'page', tone: 'text-emerald-400', target: '/testcases/new' },
    engagement: { id: 'engagement', label: 'Engagement', icon: Briefcase, permission: 'create_engagement', kind: 'global', tone: 'text-primary', target: '/engagements/new' },
    note: { id: 'note', label: 'Note', icon: StickyNote, permission: 'note_create', kind: 'tab', tone: 'text-amber-400', target: 'notes' },
    vault: { id: 'vault', label: 'Vault Item', icon: KeyRound, permission: 'vault_create', kind: 'tab', tone: 'text-yellow-400', target: 'vault' },
    evidence: { id: 'evidence', label: 'Evidence', icon: FileImage, permission: 'evidence_create', kind: 'tab', tone: 'text-blue-400', target: 'evidence' },
    cleanup: { id: 'cleanup', label: 'Cleanup', icon: Trash2, permission: 'cleanup_create', kind: 'tab', tone: 'text-orange-400', target: 'cleanup' },
};

/** The stored choice as known ids, once each, at most three (the server
 *  already does this; a stale cache or an older build might not). */
export function normalizeQuickActions(raw: unknown): QuickActionId[] {
    if (!Array.isArray(raw)) return [...DEFAULT_QUICK_ACTIONS];
    const ids = raw.filter((x): x is QuickActionId => typeof x === 'string' && (QUICK_ACTION_IDS as readonly string[]).includes(x));
    return [...new Set(ids)].slice(0, MAX_QUICK_ACTIONS);
}

/** Tick / untick ``id`` in the choice; returns the same array when it's full. */
export function toggleQuickAction(current: QuickActionId[], id: QuickActionId): QuickActionId[] {
    if (current.includes(id)) return current.filter((x) => x !== id);
    if (current.length >= MAX_QUICK_ACTIONS) return current;
    return [...current, id];
}

/**
 * Where an action goes. ``engagementId`` is the engagement to use (the
 * dashboard scope, if the user may create there, or the one they picked);
 * ``null`` when there is none: a tab action then needs a pick first
 * (returns null).
 */
export function quickActionHref(def: QuickActionDef, engagementId: string | null): string | null {
    if (def.kind === 'global') return def.target;
    if (def.kind === 'page') {
        return engagementId ? `${def.target}?engagementId=${encodeURIComponent(engagementId)}` : def.target;
    }
    if (!engagementId) return null;
    return `/engagements/${encodeURIComponent(engagementId)}?tab=${def.target}&create=1`;
}
