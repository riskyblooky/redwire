'use client';

import React, { ReactNode } from 'react';
import { useAuthStore } from '@/stores/auth-store';
import { AccessDenied } from '@/components/ui/access-denied';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { useGlobalPermissions } from '@/lib/hooks/use-permissions';
import { ADMIN_SURFACE_PERMISSIONS } from '@/lib/admin-tabs';
import { Spinner } from '@/components/ui/spinner';

interface AdminGuardProps {
    children: ReactNode;
}

export function AdminGuard({ children }: AdminGuardProps) {
    const { user, isLoading } = useAuthStore();
    // Users who read every admin page enter; others may if they hold a
    // delegatable admin-surface permission (the page then shows only their tabs).
    const isAdminView = !!user?.reads_admin_settings;
    // isPending, not isLoading: a query that hasn't started yet (no user)
    // isn't loading, and would read as "no permissions" for a moment.
    const { data: myPerms = [], isPending: permsLoading } = useGlobalPermissions();

    if (isLoading || (!isAdminView && permsLoading)) {
        return (
            <DashboardLayout>
                <div className="flex h-[60vh] items-center justify-center">
                    <Spinner size="xl" className="text-primary" />
                </div>
            </DashboardLayout>
        );
    }

    const hasAdminSurface = isAdminView || ADMIN_SURFACE_PERMISSIONS.some((p) => myPerms.includes(p));
    if (!hasAdminSurface) {
        return (
            <DashboardLayout>
                <div className="flex h-[calc(100vh-200px)] items-center justify-center">
                    <AccessDenied
                        title="Administrative Access Required"
                        message="This area contains administrative controls. You need an admin role or a delegated management permission to access it."
                        backPath="/dashboard"
                    />
                </div>
            </DashboardLayout>
        );
    }

    return <>{children}</>;
}
