/**
 * The filters of the global Findings, Test Cases, Assets and Engagements
 * lists, as they appear in the URL query string. The URL is the source of truth: the list
 * pages read their filters from it (``useListParams``), the dashboard /
 * stats / client numbers link into it (``listFilterHref``), and a saved view
 * stores it (``savedViewQuery``).
 *
 * The keys are the backend list parameters, one to one, so a filter state is
 * also the request: ``severity`` / ``status`` / ``category`` / ``tag`` /
 * ``engagement_id`` / ``client_id`` repeat for several values (any of them),
 * findings, test cases and engagements take a ``created_after`` /
 * ``created_before`` day range, findings a ``created_by_id`` (creator user
 * ids), findings and assets an ``import_id`` (what one scanner import
 * created), and ``include_descendants`` (default on, left out of the URL)
 * widens a client filter to its sub-clients, as the client panel does.
 *
 * The engagements list is the exception to "keys are the request": its
 * ``status`` / ``type`` / ``client_id`` / created range are, but ``tag``
 * is sent as ``tag_ids``, ``from`` / ``to`` as ``start_date_from`` /
 * ``start_date_to`` (the start-date range it always had), and
 * ``include_proposed`` only for callers allowed proposed engagements.
 *
 * Parsing validates: an unknown enum value, a malformed id or an over-long
 * value is dropped. A well-formed value that no longer resolves (a deleted
 * tag, an engagement the caller can't see) is dropped by ``pruneFilters``
 * once the reference lists have loaded.
 */

import {
    readListParams, writeListParams, hasNonDefault, type ParamSpec, type ParamState,
} from './list-params';
import { ENGAGEMENT_STATUSES } from './engagement-status';

export type ListResource = 'findings' | 'testcases' | 'assets' | 'engagements';

export const LIST_RESOURCES: readonly ListResource[] = ['findings', 'testcases', 'assets', 'engagements'];

export const LIST_LABELS: Record<ListResource, string> = {
    findings: 'Findings',
    testcases: 'Test Cases',
    assets: 'Assets',
    engagements: 'Engagements',
};

/** Ids (UUIDs, and the slug-ish ids seeded rows use). */
const ID = /^[A-Za-z0-9_-]{1,64}$/;
/** Configurable status / detection-result keys. */
const KEY = /^[A-Za-z0-9_-]{1,50}$/;
const MAX_VALUES = 100;
/** A calendar day (the created-on range: whole UTC days, both inclusive). */
const DAY = /^\d{4}-\d{2}-\d{2}$/;

export const SEVERITIES = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'] as const;

/** The test-case result filter: run and passed / failed / without a result,
 *  or not run yet (backend RESULT_FILTERS). */
export const TESTCASE_RESULTS = ['passed', 'failed', 'no_result', 'not_run'] as const;
export const TESTCASE_RESULT_LABELS: Record<(typeof TESTCASE_RESULTS)[number], string> = {
    passed: 'Passed',
    failed: 'Failed',
    no_result: 'Executed, no result',
    not_run: 'Not run',
};

const clientScope = {
    client_id: { kind: 'array', pattern: ID, max: MAX_VALUES },
    include_descendants: { kind: 'enum', values: ['true', 'false'], default: 'true' },
} as const satisfies ParamSpec;

const scope = {
    engagement_id: { kind: 'array', pattern: ID, max: MAX_VALUES },
    ...clientScope,
} as const satisfies ParamSpec;

/** Created on or after / on or before these days (UTC, both inclusive). */
const createdRange = {
    created_after: { kind: 'string', pattern: DAY },
    created_before: { kind: 'string', pattern: DAY },
} as const satisfies ParamSpec;

/** The records one scanner import created (the import history's "View what
 *  this created" link); no picker, a chip. */
const importScope = {
    import_id: { kind: 'string', pattern: ID },
} as const satisfies ParamSpec;

export const FINDING_FILTERS = {
    severity: { kind: 'array', values: SEVERITIES },
    status: { kind: 'array', pattern: KEY, max: MAX_VALUES },
    category: { kind: 'array', maxLength: 255, max: MAX_VALUES },
    tag: { kind: 'array', pattern: ID, max: MAX_VALUES },
    ...createdRange,
    /** Creator user ids (the Stats operator links); no picker, a chip. */
    created_by_id: { kind: 'array', pattern: ID, max: MAX_VALUES },
    ...importScope,
    ...scope,
} as const satisfies ParamSpec;

export const TESTCASE_FILTERS = {
    result: { kind: 'array', values: TESTCASE_RESULTS },
    detection: { kind: 'array', pattern: KEY, max: MAX_VALUES },
    category: { kind: 'array', maxLength: 100, max: MAX_VALUES },
    tag: { kind: 'array', pattern: ID, max: MAX_VALUES },
    ...createdRange,
    ...scope,
} as const satisfies ParamSpec;

export const ASSET_FILTERS = {
    asset_type: { kind: 'array', maxLength: 100, max: MAX_VALUES },
    is_pwned: { kind: 'enum', values: ['', 'true', 'false'], default: '' },
    ...importScope,
    ...scope,
} as const satisfies ParamSpec;

export const ENGAGEMENT_STATUS_VALUES = ENGAGEMENT_STATUSES.map((s) => s.value);

export const ENGAGEMENT_FILTERS = {
    status: { kind: 'array', values: ENGAGEMENT_STATUS_VALUES },
    type: { kind: 'array', maxLength: 100, max: MAX_VALUES },
    tag: { kind: 'array', pattern: ID, max: MAX_VALUES },
    /** Start date on or after / on or before (the list's original range). */
    from: { kind: 'string', pattern: DAY },
    to: { kind: 'string', pattern: DAY },
    ...createdRange,
    ...clientScope,
    /** Mix PROPOSED engagements in (needs view_all_engagements). The list
     *  page defaults it to the browser's last choice. */
    include_proposed: { kind: 'enum', values: ['true', 'false'], default: 'false' },
} as const satisfies ParamSpec;

export const LIST_FILTERS = {
    findings: FINDING_FILTERS,
    testcases: TESTCASE_FILTERS,
    assets: ASSET_FILTERS,
    engagements: ENGAGEMENT_FILTERS,
} as const;

export type FindingFilters = ParamState<typeof FINDING_FILTERS>;
export type TestCaseFilters = ParamState<typeof TESTCASE_FILTERS>;
export type AssetFilters = ParamState<typeof ASSET_FILTERS>;
export type EngagementFilters = ParamState<typeof ENGAGEMENT_FILTERS>;
export type ListFilters<R extends ListResource> = ParamState<(typeof LIST_FILTERS)[R]>;

/** The filter keys of a list (what "Clear filters" resets). */
export function filterKeys<R extends ListResource>(resource: R): (keyof ListFilters<R>)[] {
    return Object.keys(LIST_FILTERS[resource]) as (keyof ListFilters<R>)[];
}

/** A list's filters from a query string (validated; defaults filled in). */
export function parseListFilters<R extends ListResource>(resource: R, search: URLSearchParams | string): ListFilters<R> {
    const params = typeof search === 'string' ? new URLSearchParams(search) : search;
    return readListParams(params, LIST_FILTERS[resource]) as ListFilters<R>;
}

/** The query string of these filters alone (defaults left out). */
export function serializeListFilters<R extends ListResource>(resource: R, filters: Partial<ListFilters<R>>): string {
    return writeListParams(new URLSearchParams(), LIST_FILTERS[resource], filters).toString();
}

/** A link to the list showing exactly these filters (``/findings?severity=CRITICAL``). */
export function listFilterHref<R extends ListResource>(resource: R, filters: Partial<ListFilters<R>>): string {
    const qs = serializeListFilters(resource, filters);
    return qs ? `/${resource}?${qs}` : `/${resource}`;
}

/** True when any filter differs from its default. */
export function hasActiveFilters<R extends ListResource>(resource: R, filters: ListFilters<R>): boolean {
    const spec = LIST_FILTERS[resource] as ParamSpec;
    return hasNonDefault(spec, filters as ParamState<ParamSpec>, Object.keys(spec));
}

/** A patch resetting every filter of the list to its default. */
export function clearedFilters<R extends ListResource>(resource: R): Partial<ListFilters<R>> {
    const out: Record<string, unknown> = {};
    for (const [name, k] of Object.entries(LIST_FILTERS[resource] as ParamSpec)) {
        out[name] = k.kind === 'array' ? [] : k.kind === 'enum' || k.kind === 'int' ? k.default : '';
    }
    return out as Partial<ListFilters<R>>;
}

/** Values the reference lists know about, per filter key. A key that is
 *  absent (its list hasn't loaded) is left as it is. */
export type KnownValues = Partial<Record<string, ReadonlySet<string> | readonly string[]>>;

/** The filters with every value its reference list doesn't know dropped:
 *  a saved view or shared link naming a deleted tag, or an engagement /
 *  client the caller can't see, falls back to "not filtered on that". */
export function pruneFilters<F extends object>(filters: F, known: KnownValues): F {
    const out = { ...filters } as Record<string, unknown>;
    for (const [key, values] of Object.entries(known)) {
        if (!values) continue;
        const current = out[key];
        if (!Array.isArray(current) || current.length === 0) continue;
        const set = values instanceof Set ? values : new Set(values as readonly string[]);
        const kept = current.filter((v: string) => set.has(v));
        if (kept.length !== current.length) out[key] = kept;
    }
    return out as F;
}

/** The request parameters of a list for its filters: empty filters left
 *  out, ``include_descendants`` only with a client filter, booleans as
 *  booleans. */
export function filtersToApiParams(filters: object): Record<string, string | string[] | boolean> {
    const out: Record<string, string | string[] | boolean> = {};
    for (const [key, value] of Object.entries(filters as Record<string, unknown>)) {
        if (Array.isArray(value)) {
            if (value.length) out[key] = value as string[];
        } else if (key === 'include_descendants') {
            const clients = (filters as { client_id?: string[] }).client_id;
            if (clients?.length && value === 'false') out[key] = false;
        } else if (value === 'true' || value === 'false') {
            out[key] = value === 'true';
        } else if (typeof value === 'string' && value) {
            out[key] = value;
        }
    }
    return out;
}

/** What a saved view stores: the list's current query string without the
 *  page number (a view opens on its first page). */
export function savedViewQuery(search: URLSearchParams | string, explicit?: Record<string, string | undefined>): string {
    const params = new URLSearchParams(typeof search === 'string' ? search.replace(/^\?/, '') : search);
    params.delete('page');
    // Keys whose default is this browser's remembered choice (sort, "show
    // proposed") are left out of the URL when they match it; a view saves
    // them anyway, or it opens with another browser's default.
    for (const [k, v] of Object.entries(explicit ?? {})) {
        if (v !== undefined && v !== '' && !params.has(k)) params.set(k, v);
    }
    return params.toString();
}

/** Two query strings compared as sets of key=value pairs (order-blind), so a
 *  view counts as the one on screen however its keys were ordered. */
export function sameQuery(a: string, b: string): boolean {
    const norm = (q: string) => [...new URLSearchParams(savedViewQuery(q)).entries()]
        .map(([k, v]) => `${k}=${v}`).sort().join('&');
    return norm(a) === norm(b);
}
