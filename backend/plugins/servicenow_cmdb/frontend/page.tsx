/**
 * ServiceNow CMDB — plugin landing page.
 *
 * Synced from backend/plugins/servicenow_cmdb/frontend/ into
 * frontend/src/app/plugins/servicenow-cmdb/ at build time by
 * frontend/scripts/sync-plugin-frontends.mjs. Edit HERE, not in the
 * synced copy (which is overwritten on every next dev / next build).
 */
import { Database } from 'lucide-react';
import { PageShell, PageHeader } from '@/components/layout/page-shell';

export default function ServicenowCmdbPage() {
    return (
        <PageShell>
            <PageHeader
                icon={Database}
                title="ServiceNow CMDB"
                subtitle={<>
                    Plugin frontend served from
                    <code className="ml-1 text-emerald-400">
                        backend/plugins/servicenow_cmdb/frontend/page.tsx
                    </code>
                </>}
            />
        </PageShell>
    );
}
