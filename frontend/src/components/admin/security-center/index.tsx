'use client';

import { useState } from 'react';
import { Activity, Globe, KeyRound, ListChecks, ScrollText, ShieldCheck } from 'lucide-react';
import { Tabs, TabsContent } from '@/components/ui/tabs';
import { SubTabsList, SubTabsTrigger } from '@/components/ui/sub-tabs';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useUrlTab } from '@/lib/hooks/use-url-tab';
import { SecurityOverviewTab } from './overview-tab';
import { SigninsTab } from './signins-tab';
import { TrafficTab } from './traffic-tab';
import { AccountsTab } from './accounts-tab';
import { PostureTab } from './posture-tab';
import { AuditTab } from './audit-tab';

export type SecurityTab = 'overview' | 'signins' | 'traffic' | 'accounts' | 'posture' | 'audit';
const SECURITY_TABS: readonly SecurityTab[] = ['overview', 'signins', 'traffic', 'accounts', 'posture', 'audit'];

export interface SecurityNav {
    go: (tab: SecurityTab, opts?: { ip?: string }) => void;
}

/** Admin → Security: sign-ins, web traffic, accounts & tokens, posture, audit.
 *  The sub-tab is in the URL (``?tab=security&sub=posture``). */
export function SecurityCenter() {
    const canManage = useGlobalPermission('manage_security_center');
    const [tab, setTab] = useUrlTab('sub', SECURITY_TABS, 'overview');
    const [ip, setIp] = useState<string | undefined>();

    const nav: SecurityNav = {
        go: (t, opts) => {
            setIp(opts?.ip);
            setTab(t);
        },
    };

    return (
        <Tabs value={tab} onValueChange={(v) => { setIp(undefined); setTab(v); }} className="space-y-4">
            <SubTabsList>
                <SubTabsTrigger tone="red" value="overview" icon={ShieldCheck}>Overview</SubTabsTrigger>
                <SubTabsTrigger tone="red" value="signins" icon={Activity}>Sign-ins</SubTabsTrigger>
                <SubTabsTrigger tone="red" value="traffic" icon={Globe}>Web traffic</SubTabsTrigger>
                <SubTabsTrigger tone="red" value="accounts" icon={KeyRound}>Accounts &amp; tokens</SubTabsTrigger>
                <SubTabsTrigger tone="red" value="posture" icon={ListChecks}>Posture</SubTabsTrigger>
                <SubTabsTrigger tone="red" value="audit" icon={ScrollText}>Admin audit</SubTabsTrigger>
            </SubTabsList>

            <TabsContent value="overview"><SecurityOverviewTab nav={nav} /></TabsContent>
            <TabsContent value="signins"><SigninsTab initialIp={ip} key={`s-${ip ?? ''}`} /></TabsContent>
            <TabsContent value="traffic"><TrafficTab initialIp={ip} key={`t-${ip ?? ''}`} /></TabsContent>
            <TabsContent value="accounts"><AccountsTab canManage={canManage} /></TabsContent>
            <TabsContent value="posture"><PostureTab /></TabsContent>
            <TabsContent value="audit"><AuditTab canManage={canManage} /></TabsContent>
        </Tabs>
    );
}
