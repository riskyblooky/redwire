import { Eye } from 'lucide-react';

/**
 * The line at the top of an admin section the viewer can read but not change
 * (a read-only admin, or someone holding only the view permission). The
 * section hides or disables its write controls; this says why.
 */
export function ReadOnlyNotice({ permission }: { permission?: string }) {
    return (
        <div className="flex items-center gap-2 rounded-md border border-border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
            <Eye className="h-3.5 w-3.5 shrink-0" />
            <span>
                View only.{' '}
                {permission
                    ? <>Changing these needs the <code className="font-mono">{permission}</code> permission.</>
                    : <>Only admins can change these.</>}
            </span>
        </div>
    );
}
