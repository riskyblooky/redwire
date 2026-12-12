'use client';

import { Globe } from 'lucide-react';
import { toast } from 'sonner';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { ReadOnlyNotice } from '@/components/admin/read-only-notice';
import { apiErrorMessage } from '@/lib/api';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useInfraSettings, useUpdateInfraSettings } from '@/lib/hooks/use-infra-domains';

/** Site setting: the on-demand domain DNS check (off by default). */
export function InfraSettings() {
    const { data, isLoading } = useInfraSettings();
    const update = useUpdateInfraSettings();
    const canManage = useGlobalPermission('manage_site_settings');

    const toggle = async (on: boolean) => {
        try {
            await update.mutateAsync({ dns_check_enabled: on });
            toast.success(on ? 'Domain DNS check enabled' : 'Domain DNS check disabled');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to update the DNS check setting'));
        }
    };

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                    <Globe className="h-4 w-4 text-teal-400" />
                    Infrastructure domains
                </CardTitle>
                <CardDescription>
                    Let users with <strong>infra_edit</strong> run a DNS lookup (A, AAAA, CNAME) on a domain from
                    the Infrastructure page and compare it with the servers it is linked to. Lookups go out from
                    the RedWire server through its resolvers, only when someone clicks Check now. Nothing runs
                    automatically and there are no WHOIS or categorisation lookups.
                </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
                {!canManage && <ReadOnlyNotice permission="manage_site_settings" />}
                <div className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/50 p-3">
                    <div className="space-y-0.5">
                        <Label htmlFor="infra-dns-check" className="text-sm font-medium text-slate-200">
                            Allow on-demand DNS checks
                        </Label>
                        <p className="text-xs text-slate-500">Off by default.</p>
                    </div>
                    <Switch
                        id="infra-dns-check"
                        checked={!!data?.dns_check_enabled}
                        onCheckedChange={toggle}
                        disabled={isLoading || !canManage || update.isPending}
                    />
                </div>
            </CardContent>
        </Card>
    );
}
