/**
 * The acting user on an API record: `<role>` (id), `<role>_username`,
 * `<role>_full_name`, `<role>_profile_photo` (backend `schemas/user_ref.py`),
 * e.g. `created_by`, `changed_by`, `actor`, `reviewer`.
 */
export type UserRefFields<R extends string> = {
    [K in R | `${R}_username` | `${R}_full_name` | `${R}_profile_photo`]?: string | null;
};

/** One field of an API record, by name (records are typed interfaces). */
function refField(rec: object | null | undefined, key: string): unknown {
    return (rec as Record<string, unknown> | null | undefined)?.[key];
}

/** What to call the user: full name, else username, else `fallback`
 *  (the id is set but the names are gone once the account is deleted). */
export function userRefName(rec: object | null | undefined, role: string, fallback = 'Deleted user'): string {
    if (!rec) return fallback;
    return (refField(rec, `${role}_full_name`) || refField(rec, `${role}_username`) || fallback) as string;
}

/** The `{ id, username, profile_photo }` shape `UserAvatar` takes. */
export function userRefAvatar(rec: object | null | undefined, role: string) {
    return {
        id: (refField(rec, role) ?? undefined) as string | undefined,
        username: userRefName(rec, role),
        profile_photo: (refField(rec, `${role}_profile_photo`) ?? null) as string | null,
    };
}
