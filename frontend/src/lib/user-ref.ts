/**
 * The acting user on an API record: `<role>` (id), `<role>_username`,
 * `<role>_full_name`, `<role>_profile_photo` (backend `schemas/user_ref.py`),
 * e.g. `created_by`, `changed_by`, `actor`, `reviewer`.
 */
export type UserRefFields<R extends string> = {
    [K in R | `${R}_username` | `${R}_full_name` | `${R}_profile_photo`]?: string | null;
};

/** What to call the user: full name, else username, else `fallback`
 *  (the id is set but the names are gone once the account is deleted). */
export function userRefName(rec: Record<string, any> | null | undefined, role: string, fallback = 'Deleted user'): string {
    if (!rec) return fallback;
    return rec[`${role}_full_name`] || rec[`${role}_username`] || fallback;
}

/** The `{ id, username, profile_photo }` shape `UserAvatar` takes. */
export function userRefAvatar(rec: Record<string, any> | null | undefined, role: string) {
    return {
        id: rec?.[role] ?? undefined,
        username: userRefName(rec, role),
        profile_photo: rec?.[`${role}_profile_photo`] ?? null,
    };
}
