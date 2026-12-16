import { describe, expect, it } from 'vitest';

import {
    DEFAULT_QUICK_ACTIONS, MAX_QUICK_ACTIONS, QUICK_ACTIONS, QUICK_ACTION_IDS,
    normalizeQuickActions, quickActionHref, toggleQuickAction,
} from '../quick-actions';

describe('quick action catalogue', () => {
    it('has a definition per id', () => {
        expect(Object.keys(QUICK_ACTIONS).sort()).toEqual([...QUICK_ACTION_IDS].sort());
        for (const id of QUICK_ACTION_IDS) expect(QUICK_ACTIONS[id].id).toBe(id);
    });

    it('defaults to Finding + Asset', () => {
        expect(DEFAULT_QUICK_ACTIONS).toEqual(['finding', 'asset']);
    });
});

describe('normalizeQuickActions', () => {
    it('keeps known ids once, in order, at most three', () => {
        expect(normalizeQuickActions(['note', 'bogus', 'note', 7, 'vault', 'asset', 'cleanup'])).toEqual(['note', 'vault', 'asset']);
        expect(normalizeQuickActions([])).toEqual([]);
    });

    it('falls back to the default when not a list', () => {
        expect(normalizeQuickActions(undefined)).toEqual(['finding', 'asset']);
        expect(normalizeQuickActions('finding')).toEqual(['finding', 'asset']);
    });
});

describe('toggleQuickAction', () => {
    it('adds and removes', () => {
        expect(toggleQuickAction(['finding'], 'note')).toEqual(['finding', 'note']);
        expect(toggleQuickAction(['finding', 'note'], 'finding')).toEqual(['note']);
    });

    it('refuses a fourth', () => {
        const full = ['finding', 'asset', 'note'] as const;
        expect(full.length).toBe(MAX_QUICK_ACTIONS);
        const same = [...full];
        expect(toggleQuickAction(same, 'vault')).toBe(same);
    });
});

describe('quickActionHref', () => {
    it('page actions pass the engagement when there is one', () => {
        expect(quickActionHref(QUICK_ACTIONS.finding, null)).toBe('/findings/new');
        expect(quickActionHref(QUICK_ACTIONS.asset, 'e1')).toBe('/assets/new?engagementId=e1');
    });

    it('tab actions need an engagement and open the create dialog', () => {
        expect(quickActionHref(QUICK_ACTIONS.vault, null)).toBeNull();
        expect(quickActionHref(QUICK_ACTIONS.note, 'e1')).toBe('/engagements/e1?tab=notes&create=1');
    });

    it('global actions ignore the engagement', () => {
        expect(quickActionHref(QUICK_ACTIONS.engagement, 'e1')).toBe('/engagements/new');
    });
});
