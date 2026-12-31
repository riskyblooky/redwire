'use client';

import { useState, useEffect } from 'react';
import { apiErrorMessage } from '@/lib/api';
import { useSaveSmtpSettings, useSmtpSettings, useTestSmtp, type SmtpConfig as SmtpConfigApi } from '@/lib/hooks/use-auth-settings';
import { useFormFromQuery } from '@/lib/hooks/use-form-from-query';
import { toast } from 'sonner';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Switch } from '@/components/ui/switch';
import { Mail, Send, CheckCircle2 } from 'lucide-react';
import { useAuthStore } from '@/stores/auth-store';
import { ReadOnlyNotice } from '@/components/admin/read-only-notice';
import { SubTabsList, SubTabsTrigger } from '@/components/ui/sub-tabs';
import { Tabs, TabsContent } from '@/components/ui/tabs';
import { EmailTemplateSettings } from '@/components/admin/email-template-settings';
import { Spinner } from '@/components/ui/spinner';

type SmtpConfig = SmtpForm;
interface SmtpForm extends Omit<SmtpConfigApi, 'password'> { password: string }

const DEFAULT_CONFIG: SmtpConfig = {
    enabled: false,
    host: '',
    port: 587,
    username: '',
    password: '',
    from_email: '',
    from_name: 'RedWire',
    use_tls: true,
};

/** Admin → Email: the mail server, and the emails sent through it. */
export default function EmailSettings() {
    const canManage = !!useAuthStore((s) => s.user)?.holds_every_global_permission;
    return (
        <Tabs defaultValue="smtp" className="space-y-4">
            <SubTabsList aria-label="Email settings">
                <SubTabsTrigger value="smtp">SMTP</SubTabsTrigger>
                <SubTabsTrigger value="templates">Templates</SubTabsTrigger>
            </SubTabsList>
            {!canManage && <ReadOnlyNotice />}
            {/* Kept mounted so switching tabs doesn't drop unsaved edits. */}
            <TabsContent value="smtp" forceMount className="data-[state=inactive]:hidden">
                <SmtpSettings canManage={canManage} />
            </TabsContent>
            <TabsContent value="templates" forceMount className="data-[state=inactive]:hidden">
                <EmailTemplateSettings canManage={canManage} />
            </TabsContent>
        </Tabs>
    );
}

function SmtpSettings({ canManage }: { canManage: boolean }) {
    const [config, setConfig] = useState<SmtpConfig>(DEFAULT_CONFIG);
    const [testEmail, setTestEmail] = useState('');
    const [dirty, setDirty] = useState(false);
    const smtp = useSmtpSettings();
    const saveSmtp = useSaveSmtpSettings();
    const testSmtp = useTestSmtp();
    const loading = smtp.isPending;
    const saving = saveSmtp.isPending;
    const testing = testSmtp.isPending;

    // Seed once per load; a save keeps the form as typed.
    useFormFromQuery(smtp.data, (d) => setConfig({
        ...DEFAULT_CONFIG,
        ...d,
        password: d.password === '••••••••' ? '' : d.password || '',
    }), { isDirty: dirty });
    useEffect(() => { if (smtp.isError) toast.error('Failed to load email settings'); }, [smtp.isError]);

    const handleChange = (key: keyof SmtpConfig, value: string | number | boolean) => {
        setConfig(prev => ({ ...prev, [key]: value }));
        setDirty(true);
    };

    const handleSave = async () => {
        try {
            // An empty password keeps the stored one.
            await saveSmtp.mutateAsync({ ...config, password: config.password || null });
            toast.success('Email settings saved');
            setDirty(false);
        } catch (e: unknown) {
            toast.error(apiErrorMessage(e, 'Failed to save email settings'));
        }
    };

    const handleTest = async () => {
        if (!testEmail) {
            toast.error('Enter a test email address');
            return;
        }
        try {
            const data = await testSmtp.mutateAsync(testEmail);
            if (data.success) {
                toast.success(data.message);
            } else {
                toast.error(data.message);
            }
        } catch (e: unknown) {
            toast.error(apiErrorMessage(e, 'Failed to send test email'));
        }
    };

    if (loading) {
        return (
            <div className="flex items-center justify-center py-12">
                <Spinner size="lg" className="text-slate-400" />
            </div>
        );
    }

    const inputClass = "w-full px-3 py-2 text-sm bg-slate-900/50 border border-slate-700/50 rounded-lg text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-primary/50 focus:ring-1 focus:ring-primary/30 transition-colors";
    const labelClass = "block text-xs font-medium text-slate-400 mb-1.5";

    return (
        <div className="space-y-6 max-w-2xl">
            <Card className="bg-slate-900/40 border-slate-700/50">
                <CardHeader>
                    <div className="flex items-center gap-3">
                        <div className="p-2 bg-indigo-500/10 rounded-lg">
                            <Mail className="h-5 w-5 text-indigo-400" />
                        </div>
                        <div>
                            <CardTitle className="text-lg text-slate-100">SMTP Configuration</CardTitle>
                            <CardDescription>Configure email delivery for notifications and password resets</CardDescription>
                        </div>
                    </div>
                </CardHeader>
                <CardContent className="space-y-5">
                    {/* Enabled toggle */}
                    <div className="flex items-center justify-between p-3 bg-slate-800/50 rounded-lg border border-slate-700/30">
                        <div>
                            <p className="text-sm font-medium text-slate-200">Enable Email</p>
                            <p className="text-xs text-slate-500">Allow the system to send emails</p>
                        </div>
                        <Switch
                            checked={config.enabled}
                            onCheckedChange={(v) => handleChange('enabled', v)}
                            disabled={!canManage}
                        />
                    </div>

                    {/* Server settings */}
                    <div className="grid grid-cols-2 gap-4">
                        <div>
                            <label className={labelClass}>SMTP Host</label>
                            <input
                                className={inputClass}
                                placeholder="smtp.gmail.com"
                                value={config.host}
                                onChange={(e) => handleChange('host', e.target.value)}
                                disabled={!canManage}
                            />
                        </div>
                        <div>
                            <label className={labelClass}>Port</label>
                            <input
                                className={inputClass}
                                type="number"
                                placeholder="587"
                                value={config.port}
                                onChange={(e) => handleChange('port', parseInt(e.target.value) || 587)}
                                disabled={!canManage}
                            />
                        </div>
                    </div>

                    <div className="grid grid-cols-2 gap-4">
                        <div>
                            <label className={labelClass}>Username</label>
                            <input
                                className={inputClass}
                                placeholder="user@example.com"
                                value={config.username}
                                onChange={(e) => handleChange('username', e.target.value)}
                                disabled={!canManage}
                            />
                        </div>
                        <div>
                            <label className={labelClass}>Password</label>
                            <input
                                className={inputClass}
                                type="password"
                                placeholder="••••••••"
                                value={config.password}
                                onChange={(e) => handleChange('password', e.target.value)}
                                disabled={!canManage}
                            />
                        </div>
                    </div>

                    <div className="grid grid-cols-2 gap-4">
                        <div>
                            <label className={labelClass}>From Email</label>
                            <input
                                className={inputClass}
                                placeholder="noreply@company.com"
                                value={config.from_email}
                                onChange={(e) => handleChange('from_email', e.target.value)}
                                disabled={!canManage}
                            />
                        </div>
                        <div>
                            <label className={labelClass}>From Name</label>
                            <input
                                className={inputClass}
                                placeholder="RedWire"
                                value={config.from_name}
                                onChange={(e) => handleChange('from_name', e.target.value)}
                                disabled={!canManage}
                            />
                        </div>
                    </div>

                    {/* TLS toggle */}
                    <div className="flex items-center justify-between p-3 bg-slate-800/50 rounded-lg border border-slate-700/30">
                        <div>
                            <p className="text-sm font-medium text-slate-200">Use TLS</p>
                            <p className="text-xs text-slate-500">Enable STARTTLS encryption (recommended)</p>
                        </div>
                        <Switch
                            checked={config.use_tls}
                            onCheckedChange={(v) => handleChange('use_tls', v)}
                            disabled={!canManage}
                        />
                    </div>

                    {/* Save button */}
                    {canManage && <Button
                        onClick={handleSave}
                        disabled={saving || !dirty}
                        className="w-full bg-primary hover:bg-primary/90 text-white"
                    >
                        {saving ? (
                            <><Spinner className="mr-2" /> Saving…</>
                        ) : (
                            <><CheckCircle2 className="h-4 w-4 mr-2" /> Save Email Settings</>
                        )}
                    </Button>}
                </CardContent>
            </Card>

            {/* Test email */}
            {canManage && <Card className="bg-slate-900/40 border-slate-700/50">
                <CardHeader>
                    <CardTitle className="text-base text-slate-100">Send Test Email</CardTitle>
                    <CardDescription>Verify your SMTP configuration by sending a test email</CardDescription>
                </CardHeader>
                <CardContent>
                    <div className="flex gap-3">
                        <input
                            className={inputClass + " flex-1"}
                            placeholder="test@example.com"
                            value={testEmail}
                            onChange={(e) => setTestEmail(e.target.value)}
                        />
                        <Button
                            onClick={handleTest}
                            disabled={testing || !testEmail}
                            variant="outline"
                            className="border-slate-700 hover:bg-slate-800"
                        >
                            {testing ? (
                                <Spinner />
                            ) : (
                                <><Send className="h-4 w-4 mr-2" /> Send Test</>
                            )}
                        </Button>
                    </div>
                    <p className="text-xs text-slate-500 mt-2">
                        Make sure to save your settings before sending a test email.
                    </p>
                </CardContent>
            </Card>}
        </div>
    );
}
