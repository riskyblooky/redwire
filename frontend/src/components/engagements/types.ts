/**
 * Local types for the engagement components, covering response fields that
 * lib/ does not declare yet. Candidates to move into lib/hooks once they land
 * there.
 */
import type { AssignedUser, Engagement } from '@/lib/hooks/use-engagements';
import type { Client } from '@/lib/types';

/** `UserSummary` as GET /engagements/{id} returns it: AssignedUser plus email.
 *  (Optional on the server; typed like `User.email` so members can feed UserAvatar.) */
export interface EngagementMember extends AssignedUser {
    email?: string;
}

/** EngagementResponse: lib's Engagement plus the embedded client and member emails. */
export interface EngagementDetail extends Omit<Engagement, 'assigned_users'> {
    assigned_users: EngagementMember[];
    client?: Client | null;
}
