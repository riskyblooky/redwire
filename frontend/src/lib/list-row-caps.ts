/**
 * The most rows each server-paged list may ask for in one request: its
 * endpoint's ``limit`` cap (``listing.list_params(max_limit=...)``, default
 * MAX_LIST_LIMIT = 500). An infinite-scroll list grows one window from the
 * top, so asking past the cap gets a 422 and the list is replaced by an error.
 *
 * Every ``useListPaging`` call passes ``maxRows: LIST_ROW_CAPS.<list>.max``
 * (lib/__tests__/list-row-caps.test.ts), and the backend checks each ``max``
 * here is at most the cap of every route listed
 * (backend/tests/test_list_row_caps.py). Keep one entry per line, as
 * ``key: { routes: ['GET /path', ...], max: N },``: that test parses it.
 */
export const LIST_ROW_CAPS = {
    assets: { routes: ['GET /assets'], max: 500 },
    engagements: { routes: ['GET /engagements'], max: 500 },
    findings: { routes: ['GET /findings'], max: 500 },
    testcases: { routes: ['GET /testcases'], max: 500 },
    infraServers: { routes: ['GET /infra/items'], max: 200 },
    infraDomains: { routes: ['GET /infra/domains'], max: 200 },
    intel: { routes: ['GET /intel/items'], max: 500 },
    notifications: { routes: ['GET /notifications'], max: 100 },
    operators: { routes: ['GET /admin/users'], max: 500 },
    activityFeed: { routes: ['GET /discussions/activity/feed'], max: 500 },
    activityLog: { routes: ['GET /discussions/activity'], max: 500 },
    cleanup: { routes: ['GET /cleanup-artifacts'], max: 500 },
    evidence: { routes: ['GET /engagements/{engagement_id}/evidence'], max: 500 },
    vault: { routes: ['GET /vault'], max: 500 },
    spray: { routes: ['GET /spray/campaigns'], max: 500 },
    templateLibrary: { routes: ['GET /finding-templates', 'GET /testcase-templates', 'GET /runbooks'], max: 500 },
} as const;

export type ListRowCapKey = keyof typeof LIST_ROW_CAPS;
