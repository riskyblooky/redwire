'use client';

import { ReactNode } from 'react';
import { RequirePermission } from '@/components/auth/require-permission';

// Saving needs manage_report_themes (the API's check); refuse direct links without it
// instead of opening an editor whose Save fails.
export default function EditLayout({ children }: { children: ReactNode }) {
    return (
        <RequirePermission permission="manage_report_themes" page="Report Theme Editor">
            {children}
        </RequirePermission>
    );
}
