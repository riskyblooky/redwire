/**
 * ServiceNow CMDB — plugin landing page.
 *
 * Synced from backend/plugins/servicenow_cmdb/frontend/ into
 * frontend/src/app/plugins/servicenow-cmdb/ at build time by
 * frontend/scripts/sync-plugin-frontends.mjs. Edit HERE, not in the
 * synced copy (which is overwritten on every next dev / next build).
 *
 * The shared plugin layout (frontend/src/app/plugins/layout.tsx) supplies
 * the app shell and the plugin's name as the header; render body only.
 */
export default function ServicenowCmdbPage() {
    return (
        <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-6 text-sm text-slate-400">
            CMDB lookups appear on each engagement&apos;s <span className="text-slate-200">ServiceNow CMDB</span> tab
            and on asset pages. Configure the instance under Admin › Plugins.
        </div>
    );
}
