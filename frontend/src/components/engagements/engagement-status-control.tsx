'use client';

// The status pill in the engagement header: a select for users who may
// change the status, a badge for everyone else.

import { useState } from 'react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { getErrorMessage } from '@/components/ui/confirm-dialog';
import { cn } from '@/lib/utils';
import { useUpdateEngagement, type Engagement } from '@/lib/hooks/use-engagements';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { ENGAGEMENT_STATUSES, ENGAGEMENT_STATUS_LABELS, ENGAGEMENT_STATUS_BADGE, ENGAGEMENT_STATUS_BADGE_FALLBACK, ENGAGEMENT_TERMINAL, ENGAGEMENT_PIPELINE } from '@/lib/engagement-status';
import { Spinner } from '@/components/ui/spinner';





interface EngagementStatusControlProps {
    engagement: Engagement;
    /** engagement_edit on this engagement (useCanEdit). */
    canEdit: boolean;
}

export function EngagementStatusControl({ engagement, canEdit }: EngagementStatusControlProps) {
    const updateEngagement = useUpdateEngagement();
    const canOverrideWorkflow = useGlobalPermission('override_engagement_workflow');
    const [isUpdatingStatus, setIsUpdatingStatus] = useState(false);

    // Who may change the status is what the backend accepts: engagement_edit,
    // except that a COMPLETED engagement is locked to holders of
    // override_engagement_workflow (GHSA-2gmw-jf4c-8q5g).
    const canChangeStatus = canEdit && (engagement.status !== ENGAGEMENT_TERMINAL || canOverrideWorkflow);
    // A PROPOSED engagement must show its own status (the Select rendered
    // blank for a value not in its list); it's only offered while current.
    const statusOptions = ENGAGEMENT_STATUSES.filter(
        s => s.value !== ENGAGEMENT_PIPELINE || engagement.status === ENGAGEMENT_PIPELINE);

    const handleStatusChange = async (newStatus: string) => {
        setIsUpdatingStatus(true);
        try {
            await updateEngagement.mutateAsync({ id: engagement.id, status: newStatus });
        } catch (error) {
            toast.error(getErrorMessage(error, 'Failed to update engagement status'));
        } finally {
            setIsUpdatingStatus(false);
        }
    };

    return canChangeStatus ? (
            <Select
                value={engagement.status}
                onValueChange={handleStatusChange}
                disabled={isUpdatingStatus}
            >
                <SelectTrigger className={cn(
                    "h-7 w-fit min-w-[100px] px-2 py-0 border-none shadow-none focus:ring-0 text-[11px] font-bold uppercase",
                    ENGAGEMENT_STATUS_BADGE[engagement.status] || ENGAGEMENT_STATUS_BADGE_FALLBACK
                )}>
                    {isUpdatingStatus ? (
                        <Spinner size="xs" className="mr-1" />
                    ) : (
                        <SelectValue />
                    )}
                </SelectTrigger>
                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                    {statusOptions.map((s) => (
                        <SelectItem
                            key={s.value}
                            value={s.value}
                            className={cn("my-1 mx-1 rounded-md font-medium text-[11px]", ENGAGEMENT_STATUS_BADGE[s.value])}
                        >
                            {s.label}
                        </SelectItem>
                    ))}
                </SelectContent>
            </Select>
        ) : (
            <Badge className={cn("px-2 py-0.5", ENGAGEMENT_STATUS_BADGE[engagement.status])}>
                {ENGAGEMENT_STATUS_LABELS[engagement.status] ?? engagement.status}
            </Badge>
        );
}
