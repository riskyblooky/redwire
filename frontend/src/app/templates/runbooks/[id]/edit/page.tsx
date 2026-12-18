/**
 * templates/runbooks/[id]/edit/page.tsx — Runbook Editor
 *
 * Hierarchical tree builder for runbooks (ordered collections of
 * test-case templates). Two-panel layout:
 *
 * **Left panel** — name, description, and the template tree.
 *   Tree nodes are draggable (native HTML drag-and-drop with
 *   before / inside / after drop zones). Each node shows a grip
 *   handle, expand/collapse chevron, title, category badge, and
 *   action buttons (indent ▸, outdent ◂, delete).
 *
 * **Right panel** — template palette (RunbookTemplatePalette): search,
 *   category filter, status badges, preview on hover / focus. Click adds
 *   a template as a root node, or under the tree node selected by
 *   clicking its title; already-used templates are checked and disabled.
 *
 * Tree helpers: `flattenTree`, `deepCloneTree`, `isDescendant`,
 * `extractNode`, `insertNode`. Sort-order renumbered on save.
 *
 * Sub-components: `TreeNodeList`, `DraggableTreeNode`.
 */
'use client';

import { useGlobalPermission, useGlobalPermissions } from '@/lib/hooks/use-permissions';
import { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import { useRouter, useParams } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { useAuthStore } from '@/stores/auth-store';
import { useTestCaseTemplates, TestCaseTemplate } from '@/lib/hooks/use-testcase-templates';
import { useRunbook, useCreateRunbook, useUpdateRunbook, useSubmitRunbook, RunbookItemCreate, RunbookItemTemplate } from '@/lib/hooks/use-runbooks';
import { useTemplateWorkflow } from '@/lib/hooks/use-template-workflow';
import { useTemplateDuplicate } from '@/lib/hooks/use-template-duplicate';
import { TemplateStatusBadge } from '@/components/templates/template-status-badge';
import { ReviewerFeedbackBanner } from '@/components/templates/template-review';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Badge } from '@/components/ui/badge';
import { Textarea } from '@/components/ui/textarea';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { toast } from 'sonner';
import { apiErrorMessage } from '@/lib/api';
import {
    ArrowLeft,
    Save,
    GitBranch,
    Trash2,
    ChevronRight,
    ChevronDown,
    GripVertical,
    ArrowRight,
    ArrowLeftIcon,
    Send,
    Copy,
} from 'lucide-react';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useNavigationGuard } from '@/lib/hooks/use-navigation-guard';
import { useSnapshotDirty } from '@/lib/hooks/use-snapshot-dirty';
import { Spinner } from '@/components/ui/spinner';
import { AiDraftButton } from '@/components/ui/ai-draft-button';
import { applyDraftText } from '@/lib/ai-draft';
import { AccessDenied } from '@/components/ui/access-denied';
import { RunbookTemplatePalette } from '@/components/templates/runbook-template-palette';
import { QueryError } from '@/components/ui/query-error';
import { EditLockBanner } from '@/components/collaboration/edit-lock-banner';
import { useEditPresence } from '@/lib/hooks/use-collaboration';

// ─── Types ────────────────────────────────────────────────────────
interface TreeNode {
    temp_key: string;
    template_id: string;
    // Snapshot fields used for rendering — both the full TestCaseTemplate
    // (from the templates list) and the embedded RunbookItemTemplate
    // (from a saved runbook) satisfy this shape.
    template: RunbookItemTemplate | null;
    parent_temp_key: string | null;
    sort_order: number;
    children: TreeNode[];
    expanded: boolean;
}

type DropPosition = 'before' | 'inside' | 'after';

// ─── Tree helpers ─────────────────────────────────────────────────
/** sort_order = position among siblings, at every level. */
function renumberTree(nodes: TreeNode[]): TreeNode[] {
    return nodes.map((n, i) => ({
        ...n,
        sort_order: i,
        children: renumberTree(n.children),
    }));
}

function flattenTree(nodes: TreeNode[]): RunbookItemCreate[] {
    const items: RunbookItemCreate[] = [];
    const walk = (nodeList: TreeNode[]) => {
        for (const node of nodeList) {
            items.push({
                template_id: node.template_id,
                temp_key: node.temp_key,
                parent_temp_key: node.parent_temp_key,
                sort_order: node.sort_order,
            });
            walk(node.children);
        }
    };
    walk(nodes);
    return items;
}

/** The tree's test case titles, depth first (Draft with AI context). */
function treeTitles(nodes: TreeNode[]): string[] {
    return nodes.flatMap(n => [n.template?.title ?? '', ...treeTitles(n.children)]).filter(Boolean);
}

function deepCloneTree(nodes: TreeNode[]): TreeNode[] {
    return nodes.map(n => ({ ...n, children: deepCloneTree(n.children) }));
}

/** Check if `possibleDescendantKey` is a descendant of `ancestorKey` in the tree */
function isDescendant(nodes: TreeNode[], ancestorKey: string, possibleDescendantKey: string): boolean {
    const findNode = (list: TreeNode[], key: string): TreeNode | null => {
        for (const n of list) {
            if (n.temp_key === key) return n;
            const found = findNode(n.children, key);
            if (found) return found;
        }
        return null;
    };
    const ancestor = findNode(nodes, ancestorKey);
    if (!ancestor) return false;
    const check = (node: TreeNode): boolean => {
        if (node.temp_key === possibleDescendantKey) return true;
        return node.children.some(check);
    };
    return ancestor.children.some(check);
}

/** Remove a node from the tree by key, returns [newTree, removedNode] */
function extractNode(nodes: TreeNode[], key: string): [TreeNode[], TreeNode | null] {
    let removed: TreeNode | null = null;
    const filter = (list: TreeNode[]): TreeNode[] => {
        return list.filter(n => {
            if (n.temp_key === key) {
                removed = n;
                return false;
            }
            n.children = filter(n.children);
            return true;
        });
    };
    const newTree = filter(deepCloneTree(nodes));
    return [newTree, removed];
}

/** Insert a node into the tree at a specific location */
function insertNode(
    nodes: TreeNode[],
    nodeToInsert: TreeNode,
    targetKey: string,
    position: DropPosition,
    targetParentKey: string | null
): TreeNode[] {
    if (position === 'inside') {
        // Make child of target
        const insertInto = (list: TreeNode[]): boolean => {
            for (const n of list) {
                if (n.temp_key === targetKey) {
                    nodeToInsert.parent_temp_key = n.temp_key;
                    nodeToInsert.sort_order = n.children.length;
                    n.children.push(nodeToInsert);
                    n.expanded = true;
                    return true;
                }
                if (insertInto(n.children)) return true;
            }
            return false;
        };
        insertInto(nodes);
    } else {
        // Insert before or after the target in its parent list
        const insertInList = (list: TreeNode[]): boolean => {
            for (let i = 0; i < list.length; i++) {
                if (list[i].temp_key === targetKey) {
                    const idx = position === 'before' ? i : i + 1;
                    nodeToInsert.parent_temp_key = targetParentKey;
                    list.splice(idx, 0, nodeToInsert);
                    return true;
                }
                if (insertInList(list[i].children)) return true;
            }
            return false;
        };
        insertInList(nodes);
    }
    return nodes;
}

let globalKeyCounter = 0;
function nextKey() {
    return `tk_${++globalKeyCounter}_${Date.now()}`;
}

const EMPTY_TEMPLATES: TestCaseTemplate[] = [];

// ═══════════════════════════════════════════════════════════════════
// Runbook Editor Page
// ═══════════════════════════════════════════════════════════════════
export default function RunbookEditorPage() {
    const router = useRouter();
    const params = useParams();
    const { user } = useAuthStore();
    const runbookId = params?.id as string;
    const isNew = runbookId === 'new';
    const canManage = useGlobalPermission('runbook_edit');  // what the API checks

    // ── Data ──
    const { data: existingRunbook, isLoading: rbLoading, isError: loadFailed, error: loadError, refetch: refetchRecord } = useRunbook(isNew ? undefined : runbookId);

    const isOwner = !!existingRunbook && existingRunbook.created_by === user?.id;
    const isDraft = existingRunbook?.status === 'DRAFT';
    const isSubmitted = existingRunbook?.status === 'SUBMITTED';
    const isPublished = existingRunbook?.status === 'PUBLISHED';
    const allowedToEdit = isNew
        || (isDraft && (isOwner || canManage))
        || (isPublished && canManage);
    // canManage reads false until the permissions load: wait for them (and
    // the user, for isOwner) before deciding, or the refusal flashes.
    const { isPending: permsPending } = useGlobalPermissions();
    const permsReady = !!user && !permsPending;
    const { data: rawTemplates, isLoading: tmplLoading } = useTestCaseTemplates();
    const templates = rawTemplates ?? EMPTY_TEMPLATES;
    const createRunbook = useCreateRunbook();
    const updateRunbook = useUpdateRunbook();
    const submitRunbook = useSubmitRunbook();
    const reviewed = useTemplateWorkflow().require_review.runbook;
    const { duplicate, isPending: duplicating } = useTemplateDuplicate();

    const [name, setName] = useState('');
    const [description, setDescription] = useState('');
    const [runbookType, setRunbookType] = useState('');
    const [tree, setTree] = useState<TreeNode[]>([]);
    // The tree node the palette adds under (null: top level).
    const [selectedKey, setSelectedKey] = useState<string | null>(null);
    const [saving, setSaving] = useState(false);

    // ── Configurable runbook types ──
    const { data: runbookTypes = [] } = useConfigurableTypes('runbook');

    // ── Drag state (use refs to avoid re-render storms) ──
    const [draggedKey, setDraggedKey] = useState<string | null>(null);
    const [dropTarget, setDropTarget] = useState<{ key: string; position: DropPosition } | null>(null);
    const dropTargetRef = useRef<{ key: string; position: DropPosition } | null>(null);

    const handleDropTargetChange = useCallback((target: { key: string; position: DropPosition } | null) => {
        const prev = dropTargetRef.current;
        if (prev?.key === target?.key && prev?.position === target?.position) return;
        dropTargetRef.current = target;
        setDropTarget(target);
    }, []);

    const handleDragEnd = useCallback(() => {
        setDraggedKey(null);
        dropTargetRef.current = null;
        setDropTarget(null);
    }, []);

    // ── Initialize from existing ──
    const hasInitialized = useRef(false);
    const [seeded, setSeeded] = useState(false);
    useEffect(() => {
        if (hasInitialized.current) return;
        if (existingRunbook && !isNew) {
            hasInitialized.current = true;
            setSeeded(true);
            setName(existingRunbook.name);
            setDescription(existingRunbook.description || '');
            setRunbookType(existingRunbook.runbook_type || '');

            const itemMap = new Map<string, TreeNode>();
            const roots: TreeNode[] = [];
            const idToKey = new Map<string, string>();
            for (const item of existingRunbook.items) {
                const key = nextKey();
                idToKey.set(item.id, key);
            }
            for (const item of existingRunbook.items) {
                const key = idToKey.get(item.id)!;
                const parentKey = item.parent_id ? idToKey.get(item.parent_id) || null : null;
                const tmpl = templates.find(t => t.id === item.template_id) || null;
                const node: TreeNode = {
                    temp_key: key,
                    template_id: item.template_id,
                    template: item.template ?? tmpl,
                    parent_temp_key: parentKey,
                    sort_order: item.sort_order,
                    children: [],
                    expanded: true,
                };
                itemMap.set(key, node);
            }
            for (const [, node] of itemMap) {
                if (node.parent_temp_key && itemMap.has(node.parent_temp_key)) {
                    itemMap.get(node.parent_temp_key)!.children.push(node);
                } else {
                    roots.push(node);
                }
            }
            const sortAll = (nodes: TreeNode[]) => {
                nodes.sort((a, b) => a.sort_order - b.sort_order);
                nodes.forEach(n => sortAll(n.children));
            };
            sortAll(roots);
            setTree(roots);
        }
    }, [existingRunbook, isNew, templates]);

    // ── Collect template IDs already in the tree ──
    const usedTemplateIds = useMemo(() => {
        const ids = new Set<string>();
        const walk = (nodes: TreeNode[]) => {
            for (const n of nodes) {
                ids.add(n.template_id);
                walk(n.children);
            }
        };
        walk(tree);
        return ids;
    }, [tree]);

    // ── The selected node (palette target); gone once it's removed ──
    const selectedNode = useMemo(() => {
        const find = (nodes: TreeNode[]): TreeNode | null => {
            for (const n of nodes) {
                if (n.temp_key === selectedKey) return n;
                const hit = find(n.children);
                if (hit) return hit;
            }
            return null;
        };
        return selectedKey ? find(tree) : null;
    }, [tree, selectedKey]);
    const toggleSelected = useCallback((key: string) => setSelectedKey(prev => prev === key ? null : key), []);

    // ── Add template to tree (as root, or under the selected node) ──
    const addTemplateToTree = useCallback((template: TestCaseTemplate) => {
        const node: TreeNode = {
            temp_key: nextKey(),
            template_id: template.id,
            template: template,
            parent_temp_key: null,
            sort_order: 0,
            children: [],
            expanded: true,
        };
        const underKey = selectedNode?.temp_key ?? null;
        setTree(prev => {
            if (!underKey) return [...prev, { ...node, sort_order: prev.length }];
            return insertNode(deepCloneTree(prev), node, underKey, 'inside', null);
        });
    }, [selectedNode]);

    // ── Remove node from tree ──
    const removeNode = useCallback((targetKey: string) => {
        const removeFromList = (nodes: TreeNode[]): TreeNode[] => {
            return nodes.filter(n => {
                if (n.temp_key === targetKey) return false;
                n.children = removeFromList(n.children);
                return true;
            });
        };
        setTree(prev => removeFromList(deepCloneTree(prev)));
    }, []);

    // ── Indent (make child of previous sibling) ──
    const indentNode = useCallback((targetKey: string) => {
        setTree(prev => {
            const newTree = deepCloneTree(prev);
            const findAndIndent = (nodes: TreeNode[]): boolean => {
                for (let i = 0; i < nodes.length; i++) {
                    if (nodes[i].temp_key === targetKey && i > 0) {
                        const node = nodes.splice(i, 1)[0];
                        node.parent_temp_key = nodes[i - 1].temp_key;
                        node.sort_order = nodes[i - 1].children.length;
                        nodes[i - 1].children.push(node);
                        nodes[i - 1].expanded = true;
                        return true;
                    }
                    if (findAndIndent(nodes[i].children)) return true;
                }
                return false;
            };
            findAndIndent(newTree);
            return newTree;
        });
    }, []);

    // ── Outdent (move to parent's level) ──
    const outdentNode = useCallback((targetKey: string) => {
        setTree(prev => {
            const newTree = deepCloneTree(prev);
            const findAndOutdent = (nodes: TreeNode[], parentList: TreeNode[] | null, parentIndex: number | null): boolean => {
                for (let i = 0; i < nodes.length; i++) {
                    if (nodes[i].temp_key === targetKey && parentList !== null && parentIndex !== null) {
                        const node = nodes.splice(i, 1)[0];
                        node.parent_temp_key = parentList[parentIndex].parent_temp_key;
                        node.sort_order = parentIndex + 1;
                        parentList.splice(parentIndex + 1, 0, node);
                        return true;
                    }
                    if (findAndOutdent(nodes[i].children, nodes, i)) return true;
                }
                return false;
            };
            findAndOutdent(newTree, null, null);
            return newTree;
        });
    }, []);

    // ── Toggle expand ──
    const toggleExpand = useCallback((targetKey: string) => {
        setTree(prev => {
            const newTree = deepCloneTree(prev);
            const findAndToggle = (nodes: TreeNode[]): boolean => {
                for (const node of nodes) {
                    if (node.temp_key === targetKey) {
                        node.expanded = !node.expanded;
                        return true;
                    }
                    if (findAndToggle(node.children)) return true;
                }
                return false;
            };
            findAndToggle(newTree);
            return newTree;
        });
    }, []);

    // ── Drag & Drop: move node ──
    const moveNode = useCallback((sourceKey: string, targetKey: string, position: DropPosition) => {
        setTree(prev => {
            // Don't drop onto itself
            if (sourceKey === targetKey) return prev;
            // Don't drop a parent into its own descendant
            if (isDescendant(prev, sourceKey, targetKey)) return prev;

            const [treeWithout, removed] = extractNode(prev, sourceKey);
            if (!removed) return prev;

            // Find the target's parent key
            let targetParentKey: string | null = null;
            const findParent = (nodes: TreeNode[], parentKey: string | null): boolean => {
                for (const n of nodes) {
                    if (n.temp_key === targetKey) {
                        targetParentKey = parentKey;
                        return true;
                    }
                    if (findParent(n.children, n.temp_key)) return true;
                }
                return false;
            };
            findParent(treeWithout, null);

            return insertNode(treeWithout, removed, targetKey, position, targetParentKey);
        });
    }, []);

    // What Save sends; also the leave-page guard's dirty snapshot.
    const saveItems = useMemo(() => flattenTree(renumberTree(tree)), [tree]);
    const isDirty = useSnapshotDirty({ name, description, runbookType, items: saveItems }, isNew || seeded);
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const { navigateWithGuard } = useNavigationGuard(isDirty, confirm);

    // Submitting is the creator's (backend: creator only), from a draft.
    const canSubmit = isNew || (isDraft && isOwner);
    /** Submit a saved draft, then back to the library (the draft stays saved if it fails). */
    const submitSaved = async (id: string) => {
        try {
            await submitRunbook.mutateAsync({ id });
            toast.success(reviewed ? 'Submitted for review' : 'Published');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Saved, but failed to submit'));
        }
        router.push('/templates?tab=runbooks');
    };
    /** A DRAFT copy of the saved runbook, opened here (unsaved edits aren't copied). */
    const handleDuplicate = async () => {
        if (!existingRunbook) return;
        if (isDirty && !(await confirm({
            title: 'Duplicate the saved version?',
            description: 'The copy is made from the last saved version; your unsaved changes here are discarded.',
            confirmLabel: 'Duplicate',
            variant: 'warning',
        }))) return;
        await duplicate({ kind: 'runbook', record: existingRunbook });
    };

    // ── Save ── (`andSubmit` then submits the draft; publishes when review is off)
    const handleSave = async (andSubmit = false) => {
        if (!name.trim()) {
            toast.error('Name is required');
            return;
        }
        setSaving(true);
        try {
            const items = saveItems;

            let savedId = runbookId;
            if (isNew) {
                savedId = (await createRunbook.mutateAsync({ name, description, runbook_type: runbookType || undefined, items })).id;
                toast.success('Runbook created');
            } else {
                await updateRunbook.mutateAsync({ id: runbookId, name, description, runbook_type: runbookType || null, items });
                toast.success('Runbook updated');
            }
            if (andSubmit) {
                await submitSaved(savedId);
                return;
            }
            router.push('/templates?tab=runbooks');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to save runbook'));
        } finally {
            setSaving(false);
        }
    };

    // ── Count total items ──
    const countItems = (nodes: TreeNode[]): number => {
        return nodes.reduce((sum, n) => sum + 1 + countItems(n.children), 0);
    };

    // Others with this runbook open in the editor (presence only; not co-edited).
    const otherEditors = useEditPresence('runbook', isNew ? undefined : runbookId, { enabled: !!existingRunbook && allowedToEdit });

    // A failed load must not fall through to an empty form (Save would
    // overwrite the template with it).
    if (!isNew && loadFailed) {
        return (
            <DashboardLayout>
                <QueryError title="Couldn't load this runbook" error={loadError} onRetry={() => { void refetchRecord(); }}
                    action={<Button variant="outline" size="sm" onClick={() => router.push('/templates?tab=runbooks')}>Back to templates</Button>} />
            </DashboardLayout>
        );
    }

    if (!isNew && (rbLoading || !permsReady)) {
        return (
            <DashboardLayout>
                <div className="flex items-center justify-center min-h-[400px]">
                    <Spinner size="xl" className="text-primary" />
                </div>
            </DashboardLayout>
        );
    }

    if (!isNew && !rbLoading && permsReady && !allowedToEdit) {
        return (
            <DashboardLayout>
                {isSubmitted ? (
                    <div className="flex items-center justify-center min-h-[400px] text-slate-400 text-center px-4">
                        This runbook is locked while it&apos;s pending review. Withdraw the submission (or have a reviewer reject it) before editing.
                    </div>
                ) : (
                    <AccessDenied
                        message="You don't have permission to edit this runbook."
                        backPath="/templates?tab=runbooks"
                    />
                )}
            </DashboardLayout>
        );
    }

    return (
        <DashboardLayout>
            <ConfirmDialog />
            <div className="flex flex-col min-h-full">
            {/* ── Sticky page header ── */}
            <div className="sticky top-0 z-20 bg-slate-950/90 backdrop-blur-md border-b border-slate-800/50">
                <div className="flex items-center justify-between px-6 pt-5 pb-4">
                    <div className="flex items-center gap-4">
                        <Button aria-label="Back" variant="ghost" size="icon" onClick={() => navigateWithGuard('/templates?tab=runbooks')} className="text-slate-400 hover:text-white hover:bg-slate-800">
                            <ArrowLeft className="h-5 w-5" />
                        </Button>
                        <div>
                            <h1 className="text-2xl font-bold text-white tracking-tight flex items-center gap-2">
                                <GitBranch className="h-6 w-6 text-primary" />
                                {isNew ? 'New Runbook' : 'Edit Runbook'}
                                {existingRunbook && <TemplateStatusBadge status={existingRunbook.status} />}
                            </h1>
                            <p className="text-slate-400 text-sm mt-0.5 truncate">
                                Build a hierarchical template tree for test cases
                            </p>
                        </div>
                    </div>
                    <div className="flex items-center gap-2">
                        {existingRunbook && (
                            <Button variant="outline" className="gap-2 border-slate-700" disabled={duplicating} onClick={handleDuplicate}>
                                <Copy className="h-4 w-4" /> Duplicate
                            </Button>
                        )}
                        {canSubmit && (isNew || isDirty) && (
                            <Button variant="outline" className="gap-2 border-slate-700" onClick={() => handleSave(true)} disabled={saving || submitRunbook.isPending}>
                                <Send className="h-4 w-4" />
                                {isNew ? 'Create' : 'Save'} and {reviewed ? 'submit' : 'publish'}
                            </Button>
                        )}
                        {canSubmit && !isNew && !isDirty && (
                            <Button variant="outline" className="gap-2 border-slate-700" onClick={() => submitSaved(runbookId)} disabled={submitRunbook.isPending}>
                                <Send className="h-4 w-4" />
                                {reviewed ? 'Submit for review' : 'Publish'}
                            </Button>
                        )}
                        <Button className="gap-2" onClick={() => handleSave()} disabled={saving}>
                            {saving ? <Spinner /> : <Save className="h-4 w-4" />}
                            {isNew ? 'Create Runbook' : 'Save Changes'}
                        </Button>
                    </div>
                </div>
            </div>

            <div className="p-6 max-w-7xl mx-auto space-y-6 w-full flex-1">
                <EditLockBanner otherEditors={otherEditors} className="" />
                <ReviewerFeedbackBanner status={existingRunbook?.status} note={existingRunbook?.review_note} />
                <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                    {/* Left: Runbook details + tree */}
                    <div className="lg:col-span-2 space-y-6">
                        {/* Name & Description */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardContent className="p-6 space-y-4">
                                <div>
                                    <Label className="text-slate-300">Name</Label>
                                    <Input
                                        value={name}
                                        onChange={e => setName(e.target.value)}
                                        placeholder="e.g. OWASP Web Application Pentest"
                                        className="mt-1.5 bg-slate-800/50 border-slate-700"
                                    />
                                </div>
                                <div>
                                    <Label className="text-slate-300">Type</Label>
                                    {/* Native <select> was rendering with native chrome
                                        (light background on some OSes) despite color-scheme:dark.
                                        Match the rest of the app by using the shadcn Select
                                        primitive. Empty-string is not a valid Radix Select value,
                                        so the "no type" state is represented by ``__none__`` and
                                        translated back when writing state. */}
                                    <Select
                                        value={runbookType || '__none__'}
                                        onValueChange={(v) => setRunbookType(v === '__none__' ? '' : v)}
                                    >
                                        <SelectTrigger className="mt-1.5 bg-slate-800/50 border-slate-700 text-white focus:ring-primary">
                                            <SelectValue placeholder="No type" />
                                        </SelectTrigger>
                                        <SelectContent className="bg-slate-900 border-slate-700 text-white">
                                            <SelectItem value="__none__" className="text-slate-300">No type</SelectItem>
                                            {runbookTypes.map(t => (
                                                <SelectItem key={t.id} value={t.name} className="text-white">
                                                    {t.name}
                                                </SelectItem>
                                            ))}
                                        </SelectContent>
                                    </Select>
                                </div>
                                <div>
                                    <div className="flex items-center justify-between">
                                        <Label className="text-slate-300">Description</Label>
                                        <AiDraftButton
                                            fieldLabel="Description"
                                            target={{
                                                resourceType: 'runbook_template', field: 'description',
                                                resourceId: isNew ? undefined : runbookId,
                                                // The form's values: unsaved edits, or a new runbook.
                                                recordContext: {
                                                    Name: name, Type: runbookType,
                                                    'Test cases': treeTitles(tree).slice(0, 60).join('; '),
                                                },
                                            }}
                                            getCurrentText={() => description}
                                            onApply={(text, mode) => setDescription(prev => applyDraftText(prev, text, mode))}
                                        />
                                    </div>
                                    <Textarea
                                        value={description}
                                        onChange={e => setDescription(e.target.value)}
                                        placeholder="Describe what this runbook covers…"
                                        className="mt-1.5 bg-slate-800/50 border-slate-700 min-h-[80px]"
                                    />
                                </div>
                            </CardContent>
                        </Card>

                        {/* Tree */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader>
                                <CardTitle className="text-white text-base">
                                    Template Tree
                                    <Badge variant="secondary" className="ml-2 text-xs">{countItems(tree)} items</Badge>
                                </CardTitle>
                                <CardDescription>
                                    Drag nodes to reorder or nest them. Use the grip handle to drag.
                                </CardDescription>
                            </CardHeader>
                            <CardContent>
                                {tree.length === 0 ? (
                                    <div className="text-center py-12 text-slate-500 border border-dashed border-slate-700 rounded-lg">
                                        <GitBranch className="h-10 w-10 mx-auto mb-3 opacity-20" />
                                        <p className="text-sm font-medium">No templates added yet</p>
                                        <p className="text-xs text-slate-600 mt-1">Add templates from the palette on the right</p>
                                    </div>
                                ) : (
                                    <div className="space-y-0.5">
                                        <TreeNodeList
                                            nodes={tree}
                                            depth={0}
                                            onRemove={removeNode}
                                            onIndent={indentNode}
                                            onOutdent={outdentNode}
                                            onToggleExpand={toggleExpand}
                                            draggedKey={draggedKey}
                                            dropTarget={dropTarget}
                                            onDragStart={setDraggedKey}
                                            onDragEnd={handleDragEnd}
                                            onDropTargetChange={handleDropTargetChange}
                                            onDrop={moveNode}
                                            parentKey={null}
                                            selectedKey={selectedNode?.temp_key ?? null}
                                            onSelect={toggleSelected}
                                        />
                                    </div>
                                )}
                            </CardContent>
                        </Card>
                    </div>

                    {/* Right: Template palette */}
                    <div className="space-y-4">
                        <RunbookTemplatePalette
                            templates={templates}
                            isLoading={tmplLoading}
                            usedTemplateIds={usedTemplateIds}
                            targetLabel={selectedNode ? (selectedNode.template?.title || 'Unknown template') : null}
                            onClearTarget={() => setSelectedKey(null)}
                            onAdd={addTemplateToTree}
                        />
                    </div>
                </div>
            </div>
            </div>
        </DashboardLayout>
    );
}

// ─── Tree Node Renderer with Drag & Drop ─────────────────────────
function TreeNodeList({
    nodes,
    depth,
    onRemove,
    onIndent,
    onOutdent,
    onToggleExpand,
    draggedKey,
    dropTarget,
    onDragStart,
    onDragEnd,
    onDropTargetChange,
    onDrop,
    parentKey,
    selectedKey,
    onSelect,
}: {
    nodes: TreeNode[];
    depth: number;
    onRemove: (key: string) => void;
    onIndent: (key: string) => void;
    onOutdent: (key: string) => void;
    onToggleExpand: (key: string) => void;
    draggedKey: string | null;
    dropTarget: { key: string; position: DropPosition } | null;
    onDragStart: (key: string) => void;
    onDragEnd: () => void;
    onDropTargetChange: (target: { key: string; position: DropPosition } | null) => void;
    onDrop: (sourceKey: string, targetKey: string, position: DropPosition) => void;
    parentKey: string | null;
    selectedKey: string | null;
    onSelect: (key: string) => void;
}) {
    return (
        <>
            {nodes.map((node, index) => (
                <DraggableTreeNode
                    key={node.temp_key}
                    node={node}
                    index={index}
                    depth={depth}
                    onRemove={onRemove}
                    onIndent={onIndent}
                    onOutdent={onOutdent}
                    onToggleExpand={onToggleExpand}
                    draggedKey={draggedKey}
                    dropTarget={dropTarget}
                    onDragStart={onDragStart}
                    onDragEnd={onDragEnd}
                    onDropTargetChange={onDropTargetChange}
                    onDrop={onDrop}
                    parentKey={parentKey}
                    selectedKey={selectedKey}
                    onSelect={onSelect}
                />
            ))}
        </>
    );
}

function DraggableTreeNode({
    node,
    index,
    depth,
    onRemove,
    onIndent,
    onOutdent,
    onToggleExpand,
    draggedKey,
    dropTarget,
    onDragStart,
    onDragEnd,
    onDropTargetChange,
    onDrop,
    parentKey,
    selectedKey,
    onSelect,
}: {
    node: TreeNode;
    index: number;
    depth: number;
    onRemove: (key: string) => void;
    onIndent: (key: string) => void;
    onOutdent: (key: string) => void;
    onToggleExpand: (key: string) => void;
    draggedKey: string | null;
    dropTarget: { key: string; position: DropPosition } | null;
    onDragStart: (key: string) => void;
    onDragEnd: () => void;
    onDropTargetChange: (target: { key: string; position: DropPosition } | null) => void;
    onDrop: (sourceKey: string, targetKey: string, position: DropPosition) => void;
    parentKey: string | null;
    selectedKey: string | null;
    onSelect: (key: string) => void;
}) {
    const isSelected = selectedKey === node.temp_key;
    const rowRef = useRef<HTMLDivElement>(null);
    const isDragging = draggedKey === node.temp_key;
    const isDropTarget = dropTarget?.key === node.temp_key;
    const dropPos = isDropTarget ? dropTarget.position : null;

    const handleDragStart = (e: React.DragEvent) => {
        e.dataTransfer.setData('text/plain', node.temp_key);
        e.dataTransfer.effectAllowed = 'move';
        // Slight delay so the ghost image captures the element
        requestAnimationFrame(() => onDragStart(node.temp_key));
    };

    const handleDragOver = (e: React.DragEvent) => {
        e.preventDefault();
        e.dataTransfer.dropEffect = 'move';
        if (draggedKey === node.temp_key) return;

        const rect = rowRef.current?.getBoundingClientRect();
        if (!rect) return;

        const y = e.clientY - rect.top;
        const h = rect.height;
        let position: DropPosition;

        if (y < h * 0.25) {
            position = 'before';
        } else if (y > h * 0.75) {
            position = 'after';
        } else {
            position = 'inside';
        }

        onDropTargetChange({ key: node.temp_key, position });
    };

    const handleDragLeave = (e: React.DragEvent) => {
        // Only clear if we've actually left this element entirely
        const related = e.relatedTarget as HTMLElement | null;
        if (rowRef.current && related && rowRef.current.contains(related)) return;
        if (dropTarget?.key === node.temp_key) {
            onDropTargetChange(null);
        }
    };

    const handleDrop = (e: React.DragEvent) => {
        e.preventDefault();
        const sourceKey = e.dataTransfer.getData('text/plain');
        if (sourceKey && dropTarget) {
            onDrop(sourceKey, dropTarget.key, dropTarget.position);
        }
        onDragEnd();
    };

    // Drop indicator styles
    let dropIndicatorClass = '';
    if (isDropTarget && !isDragging) {
        if (dropPos === 'before') {
            dropIndicatorClass = 'before:absolute before:top-0 before:left-0 before:right-0 before:h-[2px] before:bg-primary before:rounded-full';
        } else if (dropPos === 'after') {
            dropIndicatorClass = 'after:absolute after:bottom-0 after:left-0 after:right-0 after:h-[2px] after:bg-primary after:rounded-full';
        } else {
            dropIndicatorClass = 'ring-2 ring-primary/60 ring-inset bg-primary/10';
        }
    }

    return (
        <div>
            <div
                ref={rowRef}
                draggable
                onDragStart={handleDragStart}
                onDragOver={handleDragOver}
                onDragLeave={handleDragLeave}
                onDrop={handleDrop}
                onDragEnd={onDragEnd}
                className={`relative flex items-center gap-2 py-2 px-3 rounded-lg border transition-all group ${isDragging
                    ? 'opacity-30 border-slate-800/30 bg-slate-800/10'
                    : 'border-slate-800/60 hover:border-slate-700 bg-slate-800/20 hover:bg-slate-800/40'
                    } ${isSelected ? 'ring-1 ring-primary/60 bg-primary/10' : ''} ${dropIndicatorClass}`}
                style={{ marginLeft: `${depth * 28}px` }}
            >
                {/* Drag handle */}
                <div className="shrink-0 cursor-grab active:cursor-grabbing text-slate-600 hover:text-slate-400 transition-colors">
                    <GripVertical className="h-4 w-4" />
                </div>

                {/* Expand toggle */}
                <button
                    onClick={() => node.children.length > 0 && onToggleExpand(node.temp_key)}
                    className="shrink-0 w-5 h-5 flex items-center justify-center"
                >
                    {node.children.length > 0 ? (
                        node.expanded ? (
                            <ChevronDown className="h-4 w-4 text-slate-400" />
                        ) : (
                            <ChevronRight className="h-4 w-4 text-slate-400" />
                        )
                    ) : (
                        <div className="w-1.5 h-1.5 rounded-full bg-slate-600" />
                    )}
                </button>

                {/* Title — click to select: the palette then adds under this node */}
                <button
                    type="button"
                    onClick={() => onSelect(node.temp_key)}
                    aria-pressed={isSelected}
                    title={isSelected ? 'Selected: palette adds under this node (click to clear)' : 'Select to add palette templates under this node'}
                    className="text-sm text-white font-medium flex-1 truncate text-left rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60"
                >
                    {node.template?.title || 'Unknown template'}
                </button>

                {/* Category badge */}
                <Badge variant="outline" className="text-[10px] bg-cyan-500/10 text-cyan-400 border-cyan-500/20 shrink-0">
                    {node.template?.category || '—'}
                </Badge>

                {/* Action buttons */}
                <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity">
                    {depth > 0 && (
                        <Button aria-label="Outdent" variant="ghost" size="icon" className="h-7 w-7 text-slate-500 hover:text-white" onClick={() => onOutdent(node.temp_key)} title="Outdent">
                            <ArrowLeftIcon className="h-3.5 w-3.5" />
                        </Button>
                    )}
                    {index > 0 && (
                        <Button aria-label="Indent (make child of above)" variant="ghost" size="icon" className="h-7 w-7 text-slate-500 hover:text-white" onClick={() => onIndent(node.temp_key)} title="Indent (make child of above)">
                            <ArrowRight className="h-3.5 w-3.5" />
                        </Button>
                    )}
                    <Button aria-label="Remove" variant="ghost" size="icon" className="h-7 w-7 text-slate-500 hover:text-red-400" onClick={() => onRemove(node.temp_key)} title="Remove">
                        <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                </div>
            </div>

            {/* Children */}
            {node.expanded && node.children.length > 0 && (
                <TreeNodeList
                    nodes={node.children}
                    depth={depth + 1}
                    onRemove={onRemove}
                    onIndent={onIndent}
                    onOutdent={onOutdent}
                    onToggleExpand={onToggleExpand}
                    draggedKey={draggedKey}
                    dropTarget={dropTarget}
                    onDragStart={onDragStart}
                    onDragEnd={onDragEnd}
                    onDropTargetChange={onDropTargetChange}
                    onDrop={onDrop}
                    parentKey={node.temp_key}
                    selectedKey={selectedKey}
                    onSelect={onSelect}
                />
            )}
        </div>
    );
}
