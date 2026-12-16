import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '@/lib/fetch-page';
import { fetchAllPages } from '../fetch-all';
import { UserRole, type Client } from '../types';
import type { EngagementRole } from './use-admin-permissions';
import { useAuthStore } from '@/stores/auth-store';
import { shiftIso } from '../gantt-drag';

export interface AssignedUser {
    id: string;
    username: string;
    full_name: string | null;
    profile_photo: string | null;
    role: UserRole;
    /** schemas/user.py UserSummary.email; absent or null when unset. */
    email?: string;
}

export interface EngagementAssignment {
    user_id: string;
    engagement_id: string;
    role_id: string | null;
    role: EngagementRole | null;
}

export interface EngagementAssignmentCreate {
    user_id: string;
    role_id?: string;
}

export interface EngagementPhase {
    id: string;
    engagement_id: string;
    phase_name: string;
    sort_order: number;
    planned_start: string | null;
    planned_end: string | null;
}

export interface Engagement {
    custom_fields?: Record<string, unknown>;
    id: string;
    name: string;
    client_name: string;
    client_id?: string;
    engagement_type: string;
    status: string;
    description: string | null;
    scope: string | null;
    objectives: string | null;
    start_date: string | null;  // null on legacy and imported engagements
    end_date: string | null;
    created_by: string;
    created_at: string;
    updated_at: string;
    assigned_users: AssignedUser[];
    assignment_details: EngagementAssignment[];
    phases: EngagementPhase[];
    tags: Array<{ id: string; name: string; color: string | null }>;
    /** The linked client record, when the engagement has one. */
    client?: Client | null;
    marking_profile_id?: string | null;
    default_classification_level?: string | null;
    default_classification_suffix?: string | null;
    ceiling_classification_level?: string | null;
    allowed_score_models?: string[] | null;
    default_score_model?: string | null;
}

export interface EngagementCreate {
    name: string;
    client_name: string;
    client_id?: string;
    engagement_type: string;
    status?: string;
    description?: string;
    scope?: string;
    objectives?: string;
    start_date?: string;
    end_date?: string;
    assigned_user_ids?: string[];
    assignments?: EngagementAssignmentCreate[];
    // Optional tag ids on create. Empty array / omission = no tags.
    tag_ids?: string[];
    marking_profile_id?: string | null;
    default_classification_level?: string | null;
    default_classification_suffix?: string | null;
    ceiling_classification_level?: string | null;
    allowed_score_models?: string[] | null;
    default_score_model?: string | null;
}

// null clears an optional field; undefined leaves it unchanged.
export interface EngagementUpdate extends Omit<Partial<EngagementCreate>, 'client_id' | 'end_date'> {
    id: string;
    client_id?: string | null;
    end_date?: string | null;
}

// Fetch all engagements. Pass `includeProposed` for admins / team leads
// who want to see PROPOSED rows mixed in with the rest. The backend
// 403s if a non-privileged caller asks for them.
export function useEngagements(options?: { includeProposed?: boolean }) {
    const includeProposed = !!options?.includeProposed;
    return useQuery({
        queryKey: ['engagements', { includeProposed }],
        queryFn: async () => {
            // Callers of this hook expect the full engagement list for
            // pickers/dropdowns (asset new, finding new, calendar, dashboard,
            // etc.) — every page, not just the first 500. The paginated
            // /engagements list page uses `useEngagementsPage` instead.
            return fetchAllPages<Engagement>('/engagements', includeProposed ? { include_proposed: true } : {});
        },
        staleTime: 30_000,
    });
}

export interface EngagementsPage {
    items: Engagement[];
    total: number;
    page: number;      // 1-indexed for display
    pageSize: number;
}

export interface EngagementsPageQuery {
    includeProposed?: boolean;
    mine?: boolean;     // restrict to the caller's assignments (for all-access users)
    page?: number;      // 1-indexed
    pageSize?: number;
    q?: string;
    status?: string[];  // EngagementStatus values; any of them (empty: no filter)
    type?: string[];    // engagement_type values; any of them (empty: no filter)
    startDateFrom?: string;   // ISO date
    startDateTo?: string;     // ISO date
    createdAfter?: string;    // YYYY-MM-DD, created on or after (UTC)
    createdBefore?: string;   // YYYY-MM-DD, created on or before (UTC)
    clientIds?: string[];     // client ids; with includeDescendants (default) their sub-clients too
    includeDescendants?: boolean;
    tagIds?: string[];        // filter to engagements carrying any of these tag ids
    sortBy?: 'name' | 'engagement_type' | 'status' | 'start_date' | 'end_date' | 'created_at';
    sortOrder?: 'asc' | 'desc';
}

/**
 * Paginated engagements list, used by the /engagements page. Backend sets
 * ``X-Total-Count`` with the pre-pagination row count so the client can
 * render page controls; the header is exposed via CORS in main.py.
 * ``placeholderData`` keeps the prior page visible during the next fetch
 * so page-flip doesn't flicker.
 *
 * Search / filter / sort all execute server-side (see
 * ``backend/routers/engagements.py::get_engagements``) — the returned page
 * already reflects the whole matching dataset, not just the current window.
 */
export function useEngagementsPage(options?: EngagementsPageQuery, enabled: boolean = true) {
    const includeProposed = !!options?.includeProposed;
    const mine = !!options?.mine;
    const page = Math.max(1, options?.page ?? 1);
    const pageSize = options?.pageSize ?? 25;
    const skip = (page - 1) * pageSize;
    const q = options?.q?.trim() || '';
    const statusFilter = options?.status ?? [];
    const typeFilter = options?.type ?? [];
    const dateFrom = options?.startDateFrom || '';
    const dateTo = options?.startDateTo || '';
    const createdAfter = options?.createdAfter || '';
    const createdBefore = options?.createdBefore || '';
    const clientIds = options?.clientIds ?? [];
    const includeDescendants = options?.includeDescendants ?? true;
    const tagIds = options?.tagIds || [];
    const sortBy = options?.sortBy || 'start_date';
    const sortOrder = options?.sortOrder || 'desc';

    return useQuery<EngagementsPage>({
        queryKey: ['engagements', 'page', {
            includeProposed, mine, page, pageSize, q, statusFilter, typeFilter,
            dateFrom, dateTo, createdAfter, createdBefore, clientIds, includeDescendants,
            tagIds, sortBy, sortOrder,
        }],
        queryFn: async () => {
            const params = new URLSearchParams();
            params.set('skip', String(skip));
            params.set('limit', String(pageSize));
            if (includeProposed) params.set('include_proposed', 'true');
            if (mine) params.set('mine', 'true');
            if (q) params.set('q', q);
            statusFilter.forEach((v) => params.append('status', v));
            typeFilter.forEach((v) => params.append('type', v));
            if (dateFrom) params.set('start_date_from', dateFrom);
            if (dateTo) params.set('start_date_to', dateTo);
            if (createdAfter) params.set('created_after', createdAfter);
            if (createdBefore) params.set('created_before', createdBefore);
            clientIds.forEach((v) => params.append('client_id', v));
            if (clientIds.length && !includeDescendants) params.set('include_descendants', 'false');
            if (tagIds.length) params.set('tag_ids', tagIds.join(','));
            params.set('sort_by', sortBy);
            params.set('sort_order', sortOrder);
            const { data } = await api.get<ListEnvelope<Engagement>>(`/engagements?${params.toString()}`);
            return { items: data.items, total: data.total, page, pageSize };
        },
        staleTime: 30_000,
        placeholderData: (prev) => prev,
        enabled,
    });
}

// Fetch single engagement
/** The roles the caller can hand out on this engagement (needs
 *  engagement_manage_members there, not the admin manage_engagement_roles). */
export function useAssignableRoles(engagementId: string | undefined, enabled: boolean = true) {
    return useQuery<Pick<EngagementRole, 'id' | 'name' | 'description'>[]>({
        queryKey: ['engagements', engagementId, 'assignable-roles'],
        queryFn: async () => (await api.get(`/engagements/${engagementId}/assignable-roles`)).data,
        enabled: enabled && !!engagementId,
        staleTime: 60_000,
    });
}

/** What an export of the engagement would carry (shown before downloading). */
export interface EngagementExportPreview {
    contains_plaintext_secrets?: boolean;
    vault_item_count?: number;
    webhook_rule_count?: number;
}

/** The export preview. Always refetched when the export dialog opens: the
 *  secrets warning must reflect the engagement as it is now. */
export function useEngagementExportPreview(engagementId: string) {
    return useQuery({
        queryKey: ['engagements', engagementId, 'export-preview'],
        queryFn: async () => (await api.get<EngagementExportPreview>(`/engagements/${engagementId}/export/preview`)).data,
        enabled: !!engagementId,
        staleTime: 0,
        gcTime: 0,
    });
}

export function useEngagement(id: string) {
    return useQuery({
        queryKey: ['engagements', id],
        queryFn: async () => {
            const { data } = await api.get<Engagement>(`/engagements/${id}`);
            return data;
        },
        enabled: !!id,
        staleTime: 30_000,
    });
}

/** Per-resource counts for the tab badges. A count is left out when the
 *  caller lacks that resource's view permission (its tab is hidden too). */
export interface EngagementCounts {
    assets?: number;
    testcases?: number;
    testcases_executed?: number;
    findings?: number;
    findings_critical?: number;
    notes?: number;
    vault?: number;
    evidence?: number;
    cleanup?: number;
    cleanup_pending?: number;
    attack_techniques?: number;
}

/**
 * Lightweight per-resource counts for the engagement detail tab badges.
 * Keyed under ['engagements', id, ...] so the broad ['engagements'] and
 * ['engagements', id] invalidations already fired by resource mutations
 * refresh the badges without the detail page loading every list up front.
 */
export function useEngagementCounts(id: string) {
    return useQuery<EngagementCounts>({
        queryKey: ['engagements', id, 'counts'],
        queryFn: async () => {
            const { data } = await api.get<EngagementCounts>(`/engagements/${id}/counts`);
            return data;
        },
        enabled: !!id,
        staleTime: 30_000,
    });
}

// Create engagement
export function useCreateEngagement() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (engagement: EngagementCreate) => {
            const { data } = await api.post<Engagement>('/engagements', engagement);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['engagements'] });
        },
    });
}

// Update engagement
export function useUpdateEngagement() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ id, ...engagement }: EngagementUpdate) => {
            const { data } = await api.put<Engagement>(`/engagements/${id}`, engagement);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['engagements'] });
            queryClient.invalidateQueries({ queryKey: ['engagements', data.id] });
        },
    });
}

export interface EngagementReschedule {
    id: string;
    start_date: string;
    end_date: string | null;
    /** Whole days the range moved (a move, not a resize); 0 or null leaves
     *  the phases to the backend. */
    shiftDays?: number | null;
    /** The phases as they were before this change, to tell whether the
     *  backend re-spread them (automatic layout) or left them alone. */
    phasesBefore?: EngagementPhase[];
}

const PLANNING_KEY = ['engagements', 'all-with-proposed'];
const clock = (v: string | null) => (v ? v.slice(0, 19) : null);

/**
 * Move or resize an engagement's dates (the Planning Gantt). Optimistic on
 * the Planning list, rolled back on error. Saved through PUT /engagements/{id}
 * (which logs the change); on a move, phases the backend didn't re-spread
 * (someone adjusted them) are shifted by the same number of days.
 */
export function useRescheduleEngagement() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ id, start_date, end_date, shiftDays, phasesBefore = [] }: EngagementReschedule) => {
            const { data } = await api.put<Engagement>(`/engagements/${id}`, { start_date, end_date });
            if (shiftDays && phasesBefore.length > 0) {
                const after = new Map((data.phases ?? []).map(p => [p.id, p]));
                const untouched = phasesBefore.every(p => {
                    const a = after.get(p.id);
                    return a && clock(a.planned_start) === clock(p.planned_start) && clock(a.planned_end) === clock(p.planned_end);
                });
                const dated = phasesBefore.filter(p => p.planned_start || p.planned_end);
                if (untouched && dated.length > 0) {
                    const { data: phases } = await api.put<EngagementPhase[]>(`/engagements/${id}/phases`, dated.map(p => ({
                        id: p.id,
                        planned_start: p.planned_start ? shiftIso(p.planned_start, shiftDays) : null,
                        planned_end: p.planned_end ? shiftIso(p.planned_end, shiftDays) : null,
                    })));
                    return { ...data, phases };
                }
            }
            return data;
        },
        onMutate: async ({ id, start_date, end_date, shiftDays }) => {
            await queryClient.cancelQueries({ queryKey: PLANNING_KEY });
            const previous = queryClient.getQueryData<Engagement[]>(PLANNING_KEY);
            if (previous) {
                queryClient.setQueryData<Engagement[]>(PLANNING_KEY, previous.map(e => e.id !== id ? e : {
                    ...e,
                    start_date,
                    end_date,
                    phases: shiftDays ? (e.phases ?? []).map(p => ({
                        ...p,
                        planned_start: p.planned_start ? shiftIso(p.planned_start, shiftDays) : null,
                        planned_end: p.planned_end ? shiftIso(p.planned_end, shiftDays) : null,
                    })) : e.phases,
                }));
            }
            return { previous };
        },
        onError: (_err, _vars, context) => {
            if (context?.previous) queryClient.setQueryData(PLANNING_KEY, context.previous);
        },
        onSettled: (_data, _err, { id }) => {
            queryClient.invalidateQueries({ queryKey: ['engagements'] });
            queryClient.invalidateQueries({ queryKey: ['engagements', id] });
            // Team availability and the calendar feed list engagement dates.
            queryClient.invalidateQueries({ queryKey: ['calendar'] });
        },
    });
}

// Delete engagement
export function useDeleteEngagement() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/engagements/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['engagements'] });
        },
    });
}

// Fetch only PROPOSED engagements (for Planning page)
export function useProposedEngagements() {
    return useQuery({
        queryKey: ['engagements', 'proposed'],
        queryFn: async () => {
            const { data } = await api.get<Engagement[]>('/engagements/proposed');
            return data;
        },
        staleTime: 30_000,
    });
}

// Fetch ALL engagements including PROPOSED (for Planning Gantt chart)
export function useAllEngagementsIncludingProposed() {
    return useQuery({
        queryKey: ['engagements', 'all-with-proposed'],
        queryFn: async () => {
            // Every engagement: a bare request returned the default page of 25.
            return fetchAllPages<Engagement>('/engagements', { include_proposed: true });
        },
        staleTime: 30_000,
    });
}

// Update phases for an engagement. Optimistic on the Planning list (a
// dragged phase bar stays where it was dropped), rolled back on error.
export function useUpdateEngagementPhases() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ engagementId, phases }: { engagementId: string; phases: { id: string; planned_start?: string | null; planned_end?: string | null }[] }) => {
            const { data } = await api.put<EngagementPhase[]>(`/engagements/${engagementId}/phases`, phases);
            return data;
        },
        onMutate: async ({ engagementId, phases }) => {
            await queryClient.cancelQueries({ queryKey: PLANNING_KEY });
            const previous = queryClient.getQueryData<Engagement[]>(PLANNING_KEY);
            if (previous) {
                const byId = new Map(phases.map(p => [p.id, p]));
                queryClient.setQueryData<Engagement[]>(PLANNING_KEY, previous.map(e => e.id !== engagementId ? e : {
                    ...e,
                    phases: (e.phases ?? []).map(p => {
                        const u = byId.get(p.id);
                        if (!u) return p;
                        return {
                            ...p,
                            ...(u.planned_start !== undefined && { planned_start: u.planned_start }),
                            ...(u.planned_end !== undefined && { planned_end: u.planned_end }),
                        };
                    }),
                }));
            }
            return { previous };
        },
        onError: (_err, _vars, context) => {
            if (context?.previous) queryClient.setQueryData(PLANNING_KEY, context.previous);
        },
        onSettled: (_data, _err, variables) => {
            queryClient.invalidateQueries({ queryKey: ['engagements'] });
            queryClient.invalidateQueries({ queryKey: ['engagements', variables.engagementId] });
        },
    });
}

// Generate default phases for an existing engagement
export function useGenerateEngagementPhases() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (engagementId: string) => {
            const { data } = await api.post<EngagementPhase[]>(`/engagements/${engagementId}/phases/generate`);
            return data;
        },
        onSuccess: (_, engagementId) => {
            queryClient.invalidateQueries({ queryKey: ['engagements'] });
            queryClient.invalidateQueries({ queryKey: ['engagements', engagementId] });
        },
    });
}


/**
 * Whether the caller holds an engagement permission on at least one
 * engagement (e.g. `finding_create`), for create buttons that come before an
 * engagement is chosen. Roles that write every engagement pass at once;
 * otherwise false until the answer arrives.
 */
export function useHasPermissionSomewhere(permission: string): boolean {
    const writesAll = !!useAuthStore(s => s.user?.writes_every_engagement);
    const { data } = useQuery({
        queryKey: ['engagements', 'with-permission', permission],
        queryFn: async () => (await api.get<ListEnvelope<unknown>>('/engagements', { params: { permission, limit: 1 } })).data.total,
        enabled: !writesAll,
        staleTime: 60_000,
    });
    return writesAll || (data ?? 0) > 0;
}

/**
 * The engagements where the caller holds ``permission`` (e.g. a dashboard
 * quick action asking which engagement to add a vault item to). Fetched only
 * while ``enabled`` (the picker is open).
 */
export function useEngagementsWithPermission(permission: string, enabled: boolean = true) {
    return useQuery({
        queryKey: ['engagements', 'with-permission', permission, 'list'],
        queryFn: () => fetchAllPages<Engagement>('/engagements', { permission }),
        enabled,
        staleTime: 30_000,
    });
}
