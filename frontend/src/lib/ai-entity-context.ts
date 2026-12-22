/**
 * Builders that turn a record (finding / testcase / engagement / asset) into
 * the small `entityContext` bag consumed by the in-editor AI assistant. Each
 * returns human-friendly label → value pairs; empty/blank values are dropped
 * so the AI prompt only carries facts that are actually set. Keep these lean —
 * the backend caps the block, and the goal is grounding, not a full dump.
 *
 * These accept loose shapes on purpose: the same builder is used across the
 * new / edit (formData) and detail (API record) pages, whose field names line
 * up but whose TS types differ.
 */

type CtxValue = string | number | null | undefined;
type Ctx = Record<string, CtxValue>;

/** The fields each builder reads; any record or form state with them fits. */
export interface FindingContextSource { title?: CtxValue; severity?: CtxValue; cvss_score?: number | string | null; cvss_vector?: string | null; status?: CtxValue; category?: CtxValue }
export interface TestcaseContextSource { title?: CtxValue; status?: CtxValue; category?: CtxValue; priority?: CtxValue }
export interface EngagementContextSource { name?: CtxValue; engagement_type?: CtxValue; status?: CtxValue; client_name?: CtxValue }
export interface AssetContextSource { name?: CtxValue; asset_type?: CtxValue; identifier?: CtxValue; status?: CtxValue }

/** Drop null/undefined/blank values so the AI prompt stays tight. */
function compact(ctx: Ctx): Ctx {
    const out: Ctx = {};
    for (const [k, v] of Object.entries(ctx)) {
        if (v === null || v === undefined) continue;
        if (typeof v === 'string' && v.trim() === '') continue;
        out[k] = v;
    }
    return out;
}

/** Format "8.1" + "CVSS:3.1/…" into a single readable CVSS string. */
function cvss(score?: number | string | null, vector?: string | null): string | undefined {
    const s = score !== null && score !== undefined && `${score}`.trim() !== '' ? `${score}` : '';
    const v = vector && vector.trim() ? vector.trim() : '';
    if (s && v) return `${s} (${v})`;
    return s || v || undefined;
}

export function buildFindingContext(f: FindingContextSource | null | undefined): Ctx {
    if (!f) return {};
    return compact({
        Title: f.title,
        Severity: f.severity,
        CVSS: cvss(f.cvss_score, f.cvss_vector),
        Status: f.status,
        Category: f.category,
    });
}

export function buildTestcaseContext(t: TestcaseContextSource | null | undefined): Ctx {
    if (!t) return {};
    return compact({
        Title: t.title,
        Status: t.status,
        Category: t.category,
        Priority: t.priority,
    });
}

export function buildEngagementContext(e: EngagementContextSource | null | undefined): Ctx {
    if (!e) return {};
    return compact({
        Name: e.name,
        Type: e.engagement_type,
        Status: e.status,
        Client: e.client_name,
    });
}

export function buildAssetContext(a: AssetContextSource | null | undefined): Ctx {
    if (!a) return {};
    return compact({
        Name: a.name,
        Type: a.asset_type,
        Identifier: a.identifier,
        Status: a.status,
    });
}

/** A new finding's form for Draft with AI (`recordContext`): the facts above
 *  plus its narrative fields other than the one being drafted. The record
 *  isn't saved yet, so the backend has nothing to load. */
export interface FindingDraftSource extends FindingContextSource {
    description?: string; impact?: string; steps_to_reproduce?: string;
    technical_details?: string; mitigations?: string; fix_verification?: string; references?: string;
}

const FINDING_NARRATIVE: [keyof FindingDraftSource, string][] = [
    ['description', 'Description'], ['impact', 'Impact'], ['steps_to_reproduce', 'Steps to reproduce'],
    ['technical_details', 'Technical details'], ['mitigations', 'Mitigations'], ['fix_verification', 'How to confirm the fix'], ['references', 'References'],
];

export function buildFindingDraftContext(f: FindingDraftSource | null | undefined, skip: string): Ctx {
    if (!f) return {};
    const ctx = buildFindingContext(f);
    for (const [key, label] of FINDING_NARRATIVE) if (key !== skip) ctx[label] = f[key];
    return compact(ctx);
}

/** A new test case's form for Draft with AI, as buildFindingDraftContext. */
export interface TestcaseDraftSource extends TestcaseContextSource {
    description?: string; steps?: string; expected_result?: string;
}

const TESTCASE_NARRATIVE: [keyof TestcaseDraftSource, string][] = [
    ['description', 'Description'], ['steps', 'Steps'], ['expected_result', 'Expected result'],
];

export function buildTestcaseDraftContext(t: TestcaseDraftSource | null | undefined, skip: string): Ctx {
    if (!t) return {};
    const ctx = buildTestcaseContext(t);
    for (const [key, label] of TESTCASE_NARRATIVE) if (key !== skip) ctx[label] = t[key];
    return compact(ctx);
}
