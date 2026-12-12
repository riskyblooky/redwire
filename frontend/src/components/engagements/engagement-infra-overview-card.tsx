/**
 * engagement-infra-overview-card.tsx — the engagement's infrastructure
 *
 * Overview card listing the servers and domains assigned to the engagement
 * (purpose and dates), with an assign action for infra_edit holders.
 * Shown only with infra_view (GET /infra/engagements/{id} also needs
 * engagement_view, which the engagement page already implies).
 */
'use client';

import { QueryError } from '@/components/ui/query-error';
import { useState } from 'react';
import Link from 'next/link';
import { Globe, Plus, Server } from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useEngagementInfrastructure } from '@/lib/hooks/use-infra-assignments';
import { AssignInfraDialog, AssignmentRow } from '@/components/infrastructure/infra-usage-history';

export function EngagementInfraOverviewCard({ engagementId }: { engagementId: string }) {
    const canView = useGlobalPermission('infra_view');
    const canEdit = useGlobalPermission('infra_edit');
    const infraQuery = useEngagementInfrastructure(canView ? engagementId : undefined);
    const { data } = infraQuery;
    const [assignOpen, setAssignOpen] = useState(false);

    if (!canView) return null;
    const servers = data?.servers ?? [];
    const domains = data?.domains ?? [];
    const empty = servers.length === 0 && domains.length === 0;

    return (
        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
            <CardHeader className="pb-3 border-b border-slate-800/50">
                <CardTitle className="text-sm font-medium text-slate-400 flex items-center gap-2">
                    <Server className="h-4 w-4" />
                    <Link href="/infrastructure" className="hover:text-foreground">Infrastructure</Link>
                    {canEdit && (
                        <Button size="sm" variant="ghost" className="h-6 px-2 ml-auto text-xs gap-1 text-muted-foreground hover:text-foreground"
                            onClick={() => setAssignOpen(true)}>
                            <Plus className="h-3 w-3" /> Assign
                        </Button>
                    )}
                </CardTitle>
            </CardHeader>
            <CardContent className="pt-4 space-y-3">
                {infraQuery.isError ? (
                    <QueryError compact title="Couldn't load infrastructure" error={infraQuery.error}
                        onRetry={() => { void infraQuery.refetch(); }} />
                ) : !data ? null : empty ? (
                    <p className="text-xs text-muted-foreground italic">No servers or domains assigned yet.</p>
                ) : (
                    <>
                        {servers.length > 0 && (
                            <div className="space-y-1.5">
                                <div className="text-[10px] uppercase tracking-wider text-muted-foreground flex items-center gap-1">
                                    <Server className="h-3 w-3" /> Servers
                                </div>
                                {servers.map(a => <AssignmentRow key={a.id} a={a} show="target" canEdit={canEdit} />)}
                            </div>
                        )}
                        {domains.length > 0 && (
                            <div className="space-y-1.5">
                                <div className="text-[10px] uppercase tracking-wider text-muted-foreground flex items-center gap-1">
                                    <Globe className="h-3 w-3" /> Domains
                                </div>
                                {domains.map(a => <AssignmentRow key={a.id} a={a} show="target" canEdit={canEdit} />)}
                            </div>
                        )}
                    </>
                )}
            </CardContent>
            {assignOpen && <AssignInfraDialog open onOpenChange={setAssignOpen} engagementId={engagementId} />}
        </Card>
    );
}
