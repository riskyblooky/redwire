/** Pure helpers for a runbook's item tree (the apply dialog's checklist). */
import type { RunbookItem } from '@/lib/hooks/use-runbooks';

export type ItemNode = RunbookItem & { children: ItemNode[] };

/** A runbook's flat items as a sorted forest. */
export function buildItemTree(items: RunbookItem[]): ItemNode[] {
    const map = new Map<string, ItemNode>();
    const roots: ItemNode[] = [];
    for (const item of items) map.set(item.id, { ...item, children: [] });
    for (const item of items) {
        const node = map.get(item.id)!;
        if (item.parent_id && map.has(item.parent_id)) map.get(item.parent_id)!.children.push(node);
        else roots.push(node);
    }
    const sortAll = (nodes: ItemNode[]) => {
        nodes.sort((a, b) => a.sort_order - b.sort_order);
        nodes.forEach(n => sortAll(n.children));
    };
    sortAll(roots);
    return roots;
}

/** The ids of ``id`` and every item under it. */
export function subtreeIds(items: RunbookItem[], id: string): string[] {
    const out = [id];
    for (let i = 0; i < out.length; i++) {
        for (const item of items) if (item.parent_id === out[i]) out.push(item.id);
    }
    return out;
}

/** Tick or untick an item together with everything under it. */
export function toggleSubtree(items: RunbookItem[], selected: Set<string>, id: string): Set<string> {
    const next = new Set(selected);
    const on = !selected.has(id);
    for (const sid of subtreeIds(items, id)) {
        if (on) next.add(sid);
        else next.delete(sid);
    }
    return next;
}
