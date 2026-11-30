'use client';

import { ReactNode } from 'react';
import { RequirePermission } from '@/components/auth/require-permission';

// Creating an engagement needs create_engagement; the list page hides its
// New Engagement button without it, and this refuses a direct link.
export default function NewEngagementLayout({ children }: { children: ReactNode }) {
    return (
        <RequirePermission permission="create_engagement" page="New Engagement">
            {children}
        </RequirePermission>
    );
}
