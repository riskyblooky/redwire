'use client';

/**
 * The one notification-preferences editor: per event type, Site and Email
 * switches over `GET/PUT /notifications/preferences`. Lives on the profile
 * Notifications tab (`/profile?tab=notifications`); the account menu and the
 * notifications page link there rather than carrying their own copy.
 */

import { BellRing } from 'lucide-react';
import { toast } from 'sonner';
import { apiErrorMessage } from '@/lib/api';
import { useNotificationPreferences, useUpdateNotificationPreferences } from '@/lib/hooks/use-notifications';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Switch } from '@/components/ui/switch';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';

export const NOTIFICATION_PREFERENCES_HREF = '/profile?tab=notifications';

type Channel = 'site_muted' | 'email_muted';

export function NotificationPreferences() {
    const { data: preferences = [], isLoading, isError, error, refetch } = useNotificationPreferences();
    const updatePrefs = useUpdateNotificationPreferences();

    // The PUT takes the full list; flip one switch and send all rows.
    const handleToggle = (eventType: string, field: Channel, currentValue: boolean) => {
        const updated = preferences.map((p) => ({
            event_type: p.event_type,
            site_muted: field === 'site_muted' && p.event_type === eventType ? !currentValue : p.site_muted,
            email_muted: field === 'email_muted' && p.event_type === eventType ? !currentValue : p.email_muted,
        }));
        updatePrefs.mutate(updated, {
            onSuccess: () => toast.success('Notification preferences saved'),
            onError: (e) => toast.error(apiErrorMessage(e, 'Could not save notification preferences')),
        });
    };

    if (isLoading) {
        return (
            <div className="flex justify-center py-6">
                <Spinner size="lg" className="text-slate-500" />
            </div>
        );
    }
    if (isError) {
        return <QueryError error={error} title="Couldn't load notification preferences" onRetry={() => refetch()} compact />;
    }

    return (
        <div className="space-y-1">
            <div className="flex items-center text-xs text-slate-500 uppercase tracking-wider mb-3 px-1">
                <span className="flex-1">Event</span>
                <span className="w-20 text-center">Site</span>
                <span className="w-20 text-center">Email</span>
            </div>
            {preferences.map((pref) => (
                <div
                    key={pref.event_type}
                    className="flex items-center py-3 px-3 rounded-lg hover:bg-slate-800/30 transition-colors"
                >
                    <div className="flex-1 min-w-0">
                        <p className="text-sm font-medium text-white">{pref.label}</p>
                        <p className="text-xs text-slate-500">{pref.event_type}</p>
                    </div>
                    <div className="w-20 flex justify-center">
                        <Switch
                            checked={!pref.site_muted}
                            aria-label={`${pref.label}: site notifications`}
                            onCheckedChange={() => handleToggle(pref.event_type, 'site_muted', pref.site_muted)}
                        />
                    </div>
                    <div className="w-20 flex justify-center">
                        {pref.event_type === 'password_reset' ? (
                            // Account security notices ignore the mute (backend utils/account_notices.py).
                            <span className="text-xs text-slate-400">Always</span>
                        ) : (
                            <Switch
                                checked={!pref.email_muted}
                                aria-label={`${pref.label}: email notifications`}
                                onCheckedChange={() => handleToggle(pref.event_type, 'email_muted', pref.email_muted)}
                            />
                        )}
                    </div>
                </div>
            ))}
        </div>
    );
}

/** The editor in its profile-tab card. */
export function NotificationPreferencesCard() {
    return (
        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
            <CardHeader>
                <CardTitle className="text-white flex items-center gap-2 text-lg">
                    <BellRing className="h-5 w-5 text-blue-500" />
                    Notification Settings
                </CardTitle>
                <CardDescription>Choose which events you want to be notified about</CardDescription>
            </CardHeader>
            <CardContent>
                <NotificationPreferences />
            </CardContent>
        </Card>
    );
}
