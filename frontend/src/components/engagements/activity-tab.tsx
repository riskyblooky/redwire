'use client';

import { useState } from 'react';
import { Tabs, TabsContent } from '@/components/ui/tabs';
import { SubTabsList, SubTabsTrigger } from '@/components/ui/sub-tabs';
import { Rss, Table as TableIcon } from 'lucide-react';
import { LogsTab } from './logs-tab';
import { ActivityFeedTab } from './activity-feed-tab';

/**
 * The engagement "Activity" area. Two views over the same activity stream:
 *  - Feed: content-rich, chronological single-pane-of-glass (diffs + posts).
 *  - Log:  the compact audit table (the original Logs view).
 */
export function ActivityTab({ engagementId }: { engagementId: string }) {
    const [sub, setSub] = useState<'feed' | 'log'>('feed');

    return (
        <Tabs value={sub} onValueChange={(v) => setSub(v as 'feed' | 'log')} className="space-y-4">
            <SubTabsList>
                <SubTabsTrigger value="feed" tone="orange" icon={Rss}>Feed</SubTabsTrigger>
                <SubTabsTrigger value="log" tone="orange" icon={TableIcon}>Log</SubTabsTrigger>
            </SubTabsList>

            <TabsContent value="feed" className="mt-0 focus-visible:outline-hidden focus-visible:ring-0">
                <ActivityFeedTab engagementId={engagementId} />
            </TabsContent>
            <TabsContent value="log" className="mt-0 focus-visible:outline-hidden focus-visible:ring-0">
                <LogsTab engagementId={engagementId} />
            </TabsContent>
        </Tabs>
    );
}
