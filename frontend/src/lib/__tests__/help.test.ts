import { describe, expect, it } from 'vitest';
import {
    activeAnchor, helpHref, highlightParts, matchHeadingAnchors, normalizeHeading, searchTerms, tocEntries,
} from '@/lib/help';
import { getPageHelp, helpForTab, pageHelpHref } from '@/lib/page-help';
import { ADMIN_TAB_ORDER } from '@/lib/admin-tabs';

const SECTIONS = [
    { level: 1, title: 'RedWire user guide', anchor: 'redwire-user-guide' },
    { level: 2, title: 'Findings', anchor: 'findings' },
    { level: 3, title: 'Tags', anchor: 'tags' },
    { level: 2, title: 'Evidence', anchor: 'evidence' },
    { level: 3, title: 'Evidence', anchor: 'evidence-2' },
    { level: 2, title: 'Links & chains', anchor: 'links-chains' },
];

describe('helpHref', () => {
    it('links a guide, and a section of it', () => {
        expect(helpHref('user')).toBe('/help?doc=user');
        expect(helpHref('admin', 'security-center')).toBe('/help?doc=admin#security-center');
        expect(helpHref('user', null)).toBe('/help?doc=user');
    });
});

describe('tocEntries', () => {
    it('keeps h2 and h3, drops the title', () => {
        expect(tocEntries(SECTIONS).map(s => s.anchor))
            .toEqual(['findings', 'tags', 'evidence', 'evidence-2', 'links-chains']);
    });
});

describe('matchHeadingAnchors', () => {
    it('pairs rendered headings with anchors in order, repeats included', () => {
        const rendered = ['RedWire user guide', 'Findings', 'Tags', 'Evidence', 'Evidence', 'Links & chains'];
        expect(matchHeadingAnchors(rendered, SECTIONS))
            .toEqual(['redwire-user-guide', 'findings', 'tags', 'evidence', 'evidence-2', 'links-chains']);
    });

    it('ignores renderer markup and whitespace in the heading text', () => {
        expect(matchHeadingAnchors(['  Links  &  chains '], SECTIONS)).toEqual(['links-chains']);
    });

    it('skips a heading it cannot place without shifting the rest', () => {
        const rendered = ['Findings', 'Something else', 'Tags'];
        expect(matchHeadingAnchors(rendered, SECTIONS)).toEqual(['findings', null, 'tags']);
    });

    it('skips a parsed section with no rendered heading', () => {
        expect(matchHeadingAnchors(['Findings', 'Evidence'], SECTIONS)).toEqual(['findings', 'evidence']);
    });

    it('normalizes to letters and digits', () => {
        expect(normalizeHeading('JWT_SECRET / Keys (2.0.0)')).toBe('jwtsecretkeys200');
    });
});

describe('activeAnchor', () => {
    it('is the last heading above the offset', () => {
        const tops = [{ anchor: 'a', top: -400 }, { anchor: 'b', top: 40 }, { anchor: 'c', top: 600 }];
        expect(activeAnchor(tops, 120)).toBe('b');
        expect(activeAnchor(tops, 10)).toBe('a');
    });

    it('is the first heading before any has scrolled past, and null with none', () => {
        expect(activeAnchor([{ anchor: 'a', top: 300 }, { anchor: 'b', top: 900 }])).toBe('a');
        expect(activeAnchor([])).toBeNull();
    });
});

describe('search highlighting', () => {
    it('splits terms like the backend', () => {
        expect(searchTerms('  Vault  vault KEY ')).toEqual(['vault', 'key']);
    });

    it('marks every case-insensitive match of any term', () => {
        expect(highlightParts('Rotate the Vault key, then the vault.', 'vault key')).toEqual([
            { text: 'Rotate the ', hit: false },
            { text: 'Vault', hit: true },
            { text: ' ', hit: false },
            { text: 'key', hit: true },
            { text: ', then the ', hit: false },
            { text: 'vault', hit: true },
            { text: '.', hit: false },
        ]);
    });

    it('treats regex characters in the query literally', () => {
        expect(highlightParts('a (b) c', '(b)')).toEqual([
            { text: 'a ', hit: false }, { text: '(b)', hit: true }, { text: ' c', hit: false },
        ]);
        expect(highlightParts('plain', '')).toEqual([{ text: 'plain', hit: false }]);
    });
});

describe('page help deep links', () => {
    it('lands on the page section', () => {
        const help = getPageHelp('/findings')!;
        expect(pageHelpHref(help)).toBe('/help?doc=user#findings');
        expect(pageHelpHref(getPageHelp('/engagements/abc')!)).toBe('/help?doc=user#working-an-engagement');
    });

    it('uses the admin tab section when the tab has one', () => {
        const help = getPageHelp('/admin')!;
        expect(pageHelpHref(help, '?tab=security')).toBe('/help?doc=admin#security-center');
        expect(pageHelpHref(help, '?tab=about')).toBe('/help?doc=admin#system-status-admin-about');
        expect(pageHelpHref(help, '?tab=nope')).toBe('/help?doc=admin');
        expect(pageHelpHref(help, '')).toBe('/help?doc=admin');
    });

    it('maps every admin tab to a section', () => {
        const help = getPageHelp('/admin')!;
        // backend/tests/test_help_search.py checks each anchor exists in admin.md.
        expect(ADMIN_TAB_ORDER.filter((t) => !help.tabAnchors?.[t])).toEqual([]);
    });

    it('gives every admin tab its own help text in the ? popup', () => {
        const help = getPageHelp('/admin')!;
        expect(ADMIN_TAB_ORDER.filter((t) => !help.tabHelp?.[t])).toEqual([]);
        expect(helpForTab(help, '?tab=wordlists').title).toBe('Wordlists');
        expect(helpForTab(help, '').title).toBe('Admin Console');
        expect(helpForTab(help, '?tab=nope').title).toBe('Admin Console');
    });
});
