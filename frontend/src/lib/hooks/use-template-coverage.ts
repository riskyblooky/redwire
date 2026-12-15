import { useQuery } from '@tanstack/react-query';
import api from '../api';
import type { TemplateStatus } from '@/lib/types';

/** A template covering a technique (GET /template-library/attack-coverage). */
export interface CoverageTemplateRef {
    id: string;
    title: string;
    category: string | null;
    status: TemplateStatus;
}

export interface TechniqueTemplates {
    testcase_templates: CoverageTemplateRef[];
    finding_templates: CoverageTemplateRef[];
}

/** ATT&CK techniques the template libraries cover, from the templates the
 *  viewer can see (archived ones left out). A technique absent from
 *  ``techniques`` has no template. */
export interface TemplateAttackCoverage {
    techniques: Record<string, TechniqueTemplates>;
    testcase_templates_total: number;
    testcase_templates_mapped: number;
    finding_templates_total: number;
    finding_templates_mapped: number;
}

export function useTemplateAttackCoverage(enabled: boolean = true) {
    return useQuery({
        // Under the libraries' keys, so their mutations' broad invalidation refreshes it.
        queryKey: ['testcase-templates', 'attack-coverage'],
        queryFn: async () => {
            const { data } = await api.get<TemplateAttackCoverage>('/template-library/attack-coverage');
            return data;
        },
        enabled,
        staleTime: 30_000,
    });
}
