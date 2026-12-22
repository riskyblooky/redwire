/**
 * Which layout template an engagement starts from
 * (docs/report-engine-weasyprint.md 9.7): a template names the engagement
 * types it is the starting layout for (`engagement_types`). Names are the
 * configurable engagement types; compared without case or outer spaces.
 */

interface Startable {
    id: string;
    name: string;
    is_system?: boolean;
    engagement_types?: string[] | null;
}

const norm = (s: string) => s.trim().toLowerCase();

/** Whether a template is a starting layout for this engagement type. */
export function matchesEngagementType(t: Pick<Startable, 'engagement_types'>, type?: string | null): boolean {
    if (!type || !norm(type)) return false;
    const want = norm(type);
    return !!t.engagement_types?.some(x => norm(x) === want);
}

/** The template an engagement of this type starts from, or null: one an
 *  administrator made for the type before a built-in one, then by name. */
export function startingTemplateFor<T extends Startable>(templates: T[], type?: string | null): T | null {
    const hits = templates.filter(t => matchesEngagementType(t, type));
    hits.sort((a, b) => Number(!!a.is_system) - Number(!!b.is_system) || a.name.localeCompare(b.name));
    return hits[0] ?? null;
}

/** Templates for this engagement type first (in startingTemplateFor's order), then the rest by name. */
export function templatesForEngagement<T extends Startable>(templates: T[], type?: string | null): T[] {
    const first = templates.filter(t => matchesEngagementType(t, type))
        .sort((a, b) => Number(!!a.is_system) - Number(!!b.is_system) || a.name.localeCompare(b.name));
    const rest = templates.filter(t => !matchesEngagementType(t, type)).sort((a, b) => a.name.localeCompare(b.name));
    return [...first, ...rest];
}
