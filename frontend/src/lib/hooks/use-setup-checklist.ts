/**
 * First-run setup checklist (GET /admin/setup-checklist), shown as a card on
 * the dashboard to holders of view_security_center. Dismissal and the
 * hand-confirmed steps are the viewer's own preferences (use-ui-preferences).
 */
import { useQuery } from '@tanstack/react-query';
import api from '../api';

export interface SetupStep {
    id: string;
    title: string;
    detail: string;
    done: boolean;
    href: string | null;
    /** Nothing to derive it from (e.g. backups run on the host): marked done by hand. */
    manual: boolean;
}

export interface SetupChecklist {
    steps: SetupStep[];
    done: number;
    total: number;
    dismissed: boolean;
    generated_at: string;
}

export function useSetupChecklist(enabled: boolean) {
    return useQuery<SetupChecklist>({
        queryKey: ['setup-checklist'],
        queryFn: async () => (await api.get('/admin/setup-checklist')).data,
        enabled,
        staleTime: 30_000,
    });
}
