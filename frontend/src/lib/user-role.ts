/**
 * Platform role display names (the API sends the enum value, e.g.
 * `read_only_admin`). Unknown values fall back to the raw value.
 */
export const USER_ROLE_LABEL: Record<string, string> = {
    admin: 'Admin',
    read_only_admin: 'Read-Only Admin',
    team_lead: 'Team Lead',
    operator: 'Operator',
    read_only: 'Read-Only',
};

export function userRoleLabel(role: string | null | undefined): string {
    if (!role) return '';
    return USER_ROLE_LABEL[role] ?? role;
}
