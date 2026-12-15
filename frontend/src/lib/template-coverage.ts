/** Pure helpers for the template library's ATT&CK coverage view. */
import { getSubTechniques, type AttackTechnique } from '@/lib/attack-data';
import type { TechniqueTemplates } from '@/lib/hooks/use-template-coverage';

export type CoverageSource = 'both' | 'testcase' | 'finding';

/** The templates covering a technique for the chosen source(s). */
export function templatesFor(entry: TechniqueTemplates | undefined, source: CoverageSource): number {
    if (!entry) return 0;
    return (source !== 'finding' ? entry.testcase_templates.length : 0)
        + (source !== 'testcase' ? entry.finding_templates.length : 0);
}

/** Count of templates on a base technique plus its sub-techniques (a
 *  template mapped to several of them counts once). */
export function rollupCount(techniques: Record<string, TechniqueTemplates>, base: AttackTechnique,
    source: CoverageSource): number {
    const seen = new Set<string>();
    for (const id of [base.id, ...getSubTechniques(base.id).map(s => s.id)]) {
        const e = techniques[id];
        if (!e) continue;
        if (source !== 'finding') e.testcase_templates.forEach(t => seen.add(`tc:${t.id}`));
        if (source !== 'testcase') e.finding_templates.forEach(t => seen.add(`ft:${t.id}`));
    }
    return seen.size;
}
