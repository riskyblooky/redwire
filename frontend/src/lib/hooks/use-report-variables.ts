/**
 * Report variables (GET /report-variables): the {{ … }} names report text
 * can use — text blocks, library items, the cover and the page header and
 * footer. Every format fills them in when the report is generated; an
 * unknown or empty one is left as typed and listed by the pre-flight check.
 * docs/report-engine-weasyprint.md 9.4.
 */
import { useQuery } from '@tanstack/react-query';
import api from '../api';

export interface ReportVariable {
    name: string;
    group: string;
    description: string;
    example: string;
}

/** The catalogue (static per release). */
export function useReportVariables() {
    return useQuery({
        queryKey: ['report-variables'],
        queryFn: async () => (await api.get<ReportVariable[]>('/report-variables')).data,
        staleTime: Infinity,
    });
}

/** Variables grouped for a menu, in catalogue order. */
export function groupReportVariables(vars: ReportVariable[]): [string, ReportVariable[]][] {
    const groups = new Map<string, ReportVariable[]>();
    for (const v of vars) {
        const list = groups.get(v.group) ?? [];
        list.push(v);
        groups.set(v.group, list);
    }
    return [...groups.entries()];
}
