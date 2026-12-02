import type { ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';
import { cn } from '@/lib/utils';

/**
 * "Nothing here" for a list, table or chart: optional icon, a title, an
 * optional line of explanation and an optional action (usually a Button).
 */
export function EmptyState({ icon: Icon, title, description, action, className }: {
    icon?: LucideIcon;
    title: string;
    description?: ReactNode;
    action?: ReactNode;
    className?: string;
}) {
    return (
        <div className={cn('flex flex-col items-center justify-center py-12 text-center', className)}>
            {Icon && <Icon className="mb-3 h-8 w-8 text-muted-foreground/60" aria-hidden />}
            <p className="text-sm font-medium text-muted-foreground">{title}</p>
            {description && <p className="mt-1 max-w-md text-xs text-muted-foreground/80">{description}</p>}
            {action && <div className="mt-4">{action}</div>}
        </div>
    );
}
