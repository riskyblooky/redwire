'use client';

import React, { ReactNode } from 'react';
import { AccessDenied } from '@/components/ui/access-denied';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { useEngagementAccess } from '@/lib/hooks/use-permissions';
import { Spinner } from '@/components/ui/spinner';

interface EngagementWriteGateProps {
    engagementId: string | undefined;
    /** The engagement permission the page's save needs (see ownedPermission). */
    permission: string;
    /** Completes "You need the 'x' permission to …". */
    action: string;
    backPath: string;
    children: ReactNode;
}

/** The permission that applies to changing a record: the base one on your
 *  own record, the `_any` one on someone else's (the API's owner rule). */
export function ownedPermission(base: string, createdBy: string | undefined, userId: string | undefined): string {
    return createdBy && createdBy === userId ? base : `${base}_any`;
}

/**
 * Gate an edit page on an engagement permission. Waits for the caller's
 * permissions on that engagement instead of bouncing or flashing a refusal
 * while they load, then shows the page or an access-denied card. A direct
 * link to an edit page used to open a form whose save always failed.
 */
export function EngagementWriteGate({ engagementId, permission, action, backPath, children }: EngagementWriteGateProps) {
    const { can, ready } = useEngagementAccess(engagementId);
    if (!engagementId || !ready) {
        return (
            <DashboardLayout>
                <div className="flex items-center justify-center min-h-[400px]">
                    <Spinner size="xl" className="text-primary" />
                </div>
            </DashboardLayout>
        );
    }
    if (!can(permission)) {
        return (
            <DashboardLayout>
                <div className="flex h-[calc(100vh-200px)] items-center justify-center">
                    <AccessDenied
                        title="You can't edit this"
                        message={`You need the '${permission}' permission on this engagement to ${action}.`}
                        backPath={backPath}
                    />
                </div>
            </DashboardLayout>
        );
    }
    return <>{children}</>;
}
