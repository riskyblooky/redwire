/** Display labels for automation action types (rule editor, run history, dry run). */
export const ACTION_LABELS: Record<string, string> = {
    notify_users: 'Notify Users',
    notify_role: 'Notify by Role',
    webhook: 'Webhook',
    email: 'Send Email',
    add_tags: 'Add Tags',
};

export function actionLabel(type: string): string {
    return ACTION_LABELS[type] || type;
}

/** Badge classes per run / action / dry-run status. */
export const AUTOMATION_STATUS_STYLE: Record<string, string> = {
    SUCCESS: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
    WOULD_RUN: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
    PARTIAL: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
    FAILED: 'bg-red-500/10 text-red-400 border-red-500/20',
    WOULD_FAIL: 'bg-red-500/10 text-red-400 border-red-500/20',
    ERROR: 'bg-red-500/10 text-red-400 border-red-500/20',
    SKIPPED: 'bg-slate-500/10 text-slate-400 border-slate-500/20',
    WOULD_SKIP: 'bg-slate-500/10 text-slate-400 border-slate-500/20',
};

export const AUTOMATION_STATUS_LABEL: Record<string, string> = {
    SUCCESS: 'Success',
    PARTIAL: 'Partial',
    FAILED: 'Failed',
    SKIPPED: 'Skipped',
    WOULD_RUN: 'Would run',
    WOULD_SKIP: 'Would skip',
    WOULD_FAIL: 'Would fail',
    ERROR: 'Error',
};
