/**
 * A report's reference and version ("RT-2026-014", "1.0"): set per report
 * in the generator, recorded on the saved report and in the Issue dialog.
 * The theme's report reference / version are only the fallback for a report
 * that sets none (backend utils/engagement_reports.report_identity).
 */

export interface ReportIdentitySource {
    reference?: string | null;
    version?: string | null;
    issued_at?: string | null;
    generated_at: string;
}

/** The next version after `v`: its last number goes up by one ("1.0" → "1.1",
 *  "v2" → "v3", "Draft 3" → "Draft 4"); a version with no number is kept. */
export function bumpVersion(v: string): string {
    const m = /^(.*?)(\d+)(\D*)$/.exec(v.trim());
    if (!m) return v.trim();
    const n = String(Number(m[2]) + 1).padStart(m[2].length, '0');
    return `${m[1]}${n}${m[3]}`;
}

/**
 * What the generator starts with for a new report of this engagement:
 * - reference: the newest report's that has one, else the engagement's
 *   default reference, else blank (the theme's, if it has one, applies);
 * - version: the newest report's that has one, bumped once that report was
 *   issued (regenerating an unissued draft keeps its version), else blank.
 */
export function suggestReportIdentity(
    reports: ReportIdentitySource[] | undefined,
    engagementReference?: string | null,
): { reference: string; version: string } {
    const newest = [...(reports ?? [])].sort((a, b) => b.generated_at.localeCompare(a.generated_at));
    const withRef = newest.find(r => r.reference?.trim());
    const withVer = newest.find(r => r.version?.trim());
    const reference = withRef?.reference?.trim() || engagementReference?.trim() || '';
    let version = '';
    if (withVer?.version) version = withVer.issued_at ? bumpVersion(withVer.version) : withVer.version.trim();
    return { reference, version };
}
