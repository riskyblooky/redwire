'use client';

/** Edit an intel item's fields (PUT /intel/items/{id}, intel_edit). */

import { useState } from 'react';
import {
    Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import TiptapEditor from '@/components/ui/tiptap-editor';
import { Pencil } from 'lucide-react';
import { toast } from 'sonner';
import { useUpdateIntelItem, type IntelItem, type IntelItemInput } from '@/lib/hooks/use-intel';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { apiErrorMessage } from '@/lib/api';
import { Spinner } from '@/components/ui/spinner';

const NO_SEVERITY = 'NONE';

export function IntelEditDialog({ item, onClose }: { item: IntelItem; onClose: () => void }) {
    const { data: intelTypes = [] } = useConfigurableTypes('intel');
    const update = useUpdateIntelItem();
    const [form, setForm] = useState({
        title: item.title,
        item_type: item.item_type as string,
        severity: item.severity || NO_SEVERITY,
        cve_id: item.cve_id || '',
        source_url: item.source_url || '',
        content: item.content || '',
    });
    // The current type stays selectable even if it's no longer configured.
    const typeNames = Array.from(new Set([...intelTypes.map(t => t.name), item.item_type]));

    const save = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!form.title.trim()) {
            toast.error('Title is required');
            return;
        }
        // Only what changed: a feed item's source_url can be a urn: dedupe
        // key the API won't accept back, so an untouched one isn't re-sent.
        const next: IntelItemInput = {};
        if (form.title.trim() !== item.title) next.title = form.title.trim();
        if (form.item_type !== item.item_type) next.item_type = form.item_type;
        const severity = form.severity === NO_SEVERITY ? null : form.severity;
        if (severity !== (item.severity || null)) next.severity = severity;
        if ((form.cve_id.trim() || null) !== (item.cve_id || null)) next.cve_id = form.cve_id.trim() || null;
        if (form.source_url.trim() !== (item.source_url || '')) next.source_url = form.source_url.trim();
        if (form.content !== (item.content || '')) next.content = form.content;
        if (Object.keys(next).length === 0) {
            onClose();
            return;
        }
        try {
            await update.mutateAsync({ id: item.id, item: next });
            toast.success('Intel item updated');
            onClose();
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to update intel item'));
        }
    };

    return (
        <Dialog open onOpenChange={() => onClose()}>
            <DialogContent className="bg-card border-border sm:max-w-2xl max-h-[85vh] overflow-y-auto">
                <DialogHeader>
                    <DialogTitle className="flex items-center gap-2">
                        <Pencil className="h-4 w-4 text-primary" /> Edit Intel Item
                    </DialogTitle>
                    <DialogDescription>Change this item&apos;s details. Its review state is set from the item view.</DialogDescription>
                </DialogHeader>
                <form onSubmit={save} className="space-y-4">
                    <div className="space-y-2">
                        <Label className="text-sm text-muted-foreground">Title *</Label>
                        <Input value={form.title} onChange={e => setForm({ ...form, title: e.target.value })} required
                            className="bg-slate-800/50 border-slate-700" />
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                        <div className="space-y-2">
                            <Label className="text-sm text-muted-foreground">Type</Label>
                            <Select value={form.item_type} onValueChange={v => setForm({ ...form, item_type: v })}>
                                <SelectTrigger className="bg-slate-800/50 border-slate-700"><SelectValue /></SelectTrigger>
                                <SelectContent>
                                    {typeNames.map(t => <SelectItem key={t} value={t}>{t}</SelectItem>)}
                                </SelectContent>
                            </Select>
                        </div>
                        <div className="space-y-2">
                            <Label className="text-sm text-muted-foreground">Severity</Label>
                            <Select value={form.severity} onValueChange={v => setForm({ ...form, severity: v })}>
                                <SelectTrigger className="bg-slate-800/50 border-slate-700"><SelectValue /></SelectTrigger>
                                <SelectContent>
                                    <SelectItem value={NO_SEVERITY}>None</SelectItem>
                                    <SelectItem value="CRITICAL">Critical</SelectItem>
                                    <SelectItem value="HIGH">High</SelectItem>
                                    <SelectItem value="MEDIUM">Medium</SelectItem>
                                    <SelectItem value="LOW">Low</SelectItem>
                                    <SelectItem value="INFO">Info</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                    </div>
                    <div className="space-y-2">
                        <Label className="text-sm text-muted-foreground">CVE ID</Label>
                        <Input value={form.cve_id} onChange={e => setForm({ ...form, cve_id: e.target.value })}
                            className="bg-slate-800/50 border-slate-700" placeholder="CVE-2024-1234 (optional)" />
                    </div>
                    <div className="space-y-2">
                        <Label className="text-sm text-muted-foreground">Source URL</Label>
                        <Input value={form.source_url} onChange={e => setForm({ ...form, source_url: e.target.value })}
                            className="bg-slate-800/50 border-slate-700" placeholder="https://..." />
                    </div>
                    <div className="space-y-2">
                        <Label className="text-sm text-muted-foreground">Content / Notes</Label>
                        <TiptapEditor imageScope="library" value={form.content}
                            onChange={val => setForm(f => ({ ...f, content: val }))}
                            minHeight="150px" className="bg-slate-800/50 border-slate-700" />
                    </div>
                    <div className="flex justify-end gap-2 pt-2">
                        <Button type="button" variant="outline" onClick={onClose} className="border-slate-700 hover:bg-accent">Cancel</Button>
                        <Button type="submit" disabled={update.isPending}>
                            {update.isPending ? <><Spinner className="mr-2" /> Saving...</> : 'Save'}
                        </Button>
                    </div>
                </form>
            </DialogContent>
        </Dialog>
    );
}
