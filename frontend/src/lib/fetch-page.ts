import api from './api';

/** One server page of a list and the total matching the filters. */
export interface Page<T> {
    rows: T[];
    total: number;
}

/** Repeated keys for arrays (`severity=HIGH&severity=LOW`), which is what
 *  FastAPI's ``List[...]`` query parameters read; axios's default
 *  (`severity[]=`) isn't. Empty strings and empty arrays are left out. */
export function serializeListQuery(params: Record<string, unknown>): string {
    const out = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
        if (value === undefined || value === null || value === '') continue;
        if (Array.isArray(value)) value.filter((v) => v !== '' && v != null).forEach((v) => out.append(key, String(v)));
        else out.set(key, String(value));
    }
    return out.toString();
}

/** The body every paged list answers: the page's rows and the number of
 *  rows matching the filters (ignoring paging). */
export interface ListEnvelope<T> {
    items: T[];
    total: number;
}

/** GET one page of a list. */
export async function fetchPage<T>(url: string, params: Record<string, unknown>): Promise<Page<T>> {
    const { data } = await api.get<ListEnvelope<T>>(url, { params, paramsSerializer: { serialize: serializeListQuery } });
    return { rows: data.items, total: data.total };
}
