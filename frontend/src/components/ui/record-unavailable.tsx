'use client';

import React from 'react';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { AccessDenied } from '@/components/ui/access-denied';
import { isForbidden } from '@/lib/query-retry';

/**
 * What a detail page shows when its record didn't load: the access-denied
 * card when the server refused (403), otherwise "<Noun> not found." These
 * pages used to say "not found" for a refusal too.
 */
export function RecordUnavailable({ error, noun, backPath }: { error: unknown; noun: string; backPath?: string }) {
    return (
        <DashboardLayout>
            {isForbidden(error) ? (
                <div className="flex h-[calc(100vh-200px)] items-center justify-center">
                    <AccessDenied
                        title={`You can't view this ${noun.toLowerCase()}`}
                        message={`You don't have permission to view this ${noun.toLowerCase()} on its engagement.`}
                        backPath={backPath}
                    />
                </div>
            ) : (
                <div className="p-6 text-center text-red-400">{noun} not found.</div>
            )}
        </DashboardLayout>
    );
}
