/**
 * Where a record opens, from its activity / audit resource_type. Mirrors the
 * backend's utils/deep_links.resource_link so a log row and a notification
 * for the same record land on the same page. Null for types with no page
 * (user, spray, import, auth_setting, ...).
 */
export function resourceLink(resourceType: string | null | undefined, resourceId: string | null | undefined,
                             engagementId: string | null | undefined): string | null {
    const rt = (resourceType || '').toLowerCase();
    const eq = engagementId ? `?engagementId=${engagementId}` : '';
    if (resourceId) {
        if (rt === 'engagement') return `/engagements/${resourceId}`;
        if (rt === 'finding' || rt === 'asset' || rt === 'testcase') return `/${rt}s/${resourceId}${eq}`;
    }
    if (!engagementId) return null;
    switch (rt) {
        // 'vault': rows logged before the vault_item rename (kept as a fallback).
        case 'vault_item': case 'vault': return `/engagements/${engagementId}?tab=vault`;
        case 'cleanup': case 'cleanup_artifact': return `/engagements/${engagementId}?tab=cleanup`;
        case 'note': return `/engagements/${engagementId}?tab=notes` + (resourceId ? `&noteId=${resourceId}` : '');
        case 'evidence': return resourceId
            ? `/engagements/${engagementId}/evidence/${resourceId}`
            : `/engagements/${engagementId}?tab=evidence`;
        case 'infra_assignment': return `/engagements/${engagementId}`;
        case 'report_layout': return `/engagements/${engagementId}?tab=reporting`;
        case 'report_section': return `/engagements/${engagementId}?tab=reporting` + (resourceId ? `&sectionId=${resourceId}` : '');
        default: return null;
    }
}
