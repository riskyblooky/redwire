import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * A screen that shows a spinner while a query loads must also say when it
 * failed (components/ui/query-error.tsx), or a failed load reads as "nothing
 * here" or spins forever.
 *
 * Scanned: every `const { ..., isLoading, ... } = <source>` and every
 * `<name>.isLoading` in a .tsx file. Handled when the same destructure takes
 * `isError` or `error`, or the file reads `<name>.isError` / `<name>.error`
 * (`<name>` the query variable).
 *
 * ALLOWED lists the justified exceptions as `path::source` (source = the
 * hook called, or the variable whose `.isLoading` is read), with why.
 */
const PICKER = 'a picker in a form: its list fills a dropdown, and a failure leaves the dropdown empty without hiding any data';

const ALLOWED: Record<string, string> = {
    'app/assets/[id]/edit/page.tsx::useEngagements': PICKER,
    'app/assets/new/page.tsx::useEngagements': PICKER,
    'app/findings/[id]/edit/page.tsx::useTags': PICKER,
    'app/findings/new/page.tsx::useEngagements': PICKER,
    'app/findings/new/page.tsx::useTags': PICKER,
    'app/findings/new/page.tsx::useAssets': PICKER,
    'app/testcases/[id]/edit/page.tsx::useEngagements': PICKER,
    'app/testcases/[id]/edit/page.tsx::useTags': PICKER,
    'app/testcases/new/page.tsx::useEngagements': PICKER,
    'app/testcases/new/page.tsx::useTags': PICKER,
    'app/templates/runbooks/[id]/edit/page.tsx::useTestCaseTemplates': PICKER,
    'components/engagement-selector.tsx::useEngagements': PICKER,
    'components/engagements/tag-picker-field.tsx::useTags': PICKER,
    'components/intel/intel-link-dialog.tsx::useEngagements': PICKER,
    'components/templates/template-variables.tsx::useEngagements': PICKER,
    'app/dashboard/page.tsx::useDashboardStats':
        'only gates the first paint; each stat widget reads the same query and shows its own QueryError',
    'app/engagements/[id]/evidence/[eid]/page.tsx::useEngagement':
        "the evidence query decides the page (RecordUnavailable); the engagement only supplies the header's name",
    'components/layout/shell-fallback.tsx::s':
        'useAuthStore selector (`s.isLoading`), not a query',
    'components/ui/version-history-panel.tsx::useVersionHistory':
        'the history button hides when there is no history to show; its snapshot query has an error state',
};

/** `path::source` keys of the unhandled reads in one file. */
function scanSource(rel: string, s: string): string[] {
    const found: string[] = [];
    const handledVar = (v: string) => new RegExp(`\\b${v}\\.(isError|error)\\b`).test(s);
    for (const m of s.matchAll(/const\s*\{([^{}]*\bisLoading\b[^{}]*)\}\s*=\s*([^;\n]+)/g)) {
        const [, body, rawSource] = m;
        const source = rawSource.trim();
        if (/\buseAuthStore\b|\buseState\b/.test(source)) continue;
        if (/\b(isError|error)\b/.test(body)) continue;
        const variable = source.match(/^(\w+)\s*;?$/);
        if (variable && handledVar(variable[1])) continue;
        found.push(`${rel}::${source.match(/^(\w+)/)?.[1] ?? source}`);
    }
    for (const m of s.matchAll(/\b(\w+)\.isLoading\b/g)) {
        const v = m[1];
        if (handledVar(v)) continue;
        // `const { error } = v` / `const { isError } = v` elsewhere in the file.
        if (new RegExp(`\\b(isError|error)\\b[^;{}]*\\}\\s*=\\s*${v}\\b`).test(s)) continue;
        found.push(`${rel}::${v}`);
    }
    return found;
}

function scan(root: string): string[] {
    const found: string[] = [];
    const walk = (dir: string) => {
        for (const name of readdirSync(dir)) {
            const p = join(dir, name);
            if (statSync(p).isDirectory()) { if (name !== '__tests__') walk(p); continue; }
            if (!name.endsWith('.tsx')) continue;
            found.push(...scanSource(p.slice(root.length + 1).split('\\').join('/'), readFileSync(p, 'utf8')));
        }
    };
    walk(root);
    return [...new Set(found)];
}

describe('failed loads say so', () => {
    const root = join(__dirname, '..', '..');
    const found = scan(root);

    it('every query read for isLoading also handles isError / error (or is allowed, with a reason)', () => {
        expect(found.filter((k) => !(k in ALLOWED))).toEqual([]);
    });

    it('the allowlist has no stale entries', () => {
        expect(Object.keys(ALLOWED).filter((k) => !found.includes(k))).toEqual([]);
    });

    it('the scan tells handled from unhandled reads', () => {
        expect(scanSource('a.tsx', 'const { data, isLoading } = useFoo(id);')).toEqual(['a.tsx::useFoo']);
        expect(scanSource('a.tsx', 'const { data, isLoading, isError } = useFoo(id);')).toEqual([]);
        expect(scanSource('a.tsx', 'const { data, isLoading: l, error: e } = useFoo(id);')).toEqual([]);
        expect(scanSource('a.tsx', 'const q = useFoo(); if (q.isLoading) {}')).toEqual(['a.tsx::q']);
        expect(scanSource('a.tsx', 'const q = useFoo(); if (q.isError) {} if (q.isLoading) {}')).toEqual([]);
        expect(scanSource('a.tsx', 'const fooQuery = useFoo();\nconst { data, isLoading } = fooQuery;\nfooQuery.isError;')).toEqual([]);
        expect(scanSource('a.tsx', 'const { isLoading } = useAuthStore();')).toEqual([]);
    });
});
