'use client';

/**
 * The "From import" filter of the Findings and Assets lists: set by the
 * import history's "View what this created" link (``?import_id=``), shown
 * as a removable chip since there is no picker for it.
 */

import Link from 'next/link';
import { FileUp, X } from 'lucide-react';
import { FilterField } from './list-filter-bar';

export function ImportFilterChip({ importId, onClear }: { importId: string; onClear: () => void }) {
    if (!importId) return null;
    return (
        <FilterField label="Created by import">
            <div className="flex h-8 items-center">
                <span className="inline-flex h-7 items-center gap-1.5 rounded-full border border-border bg-secondary pl-2.5 pr-1 text-xs text-foreground">
                    <FileUp className="h-3 w-3 text-muted-foreground" />
                    <Link href="/imports" className="hover:underline" title={importId}>
                        Scan import {importId.slice(0, 8)}
                    </Link>
                    <button type="button" aria-label="Remove the import filter" onClick={onClear}
                        className="rounded-full p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring">
                        <X className="h-3 w-3" />
                    </button>
                </span>
            </div>
        </FilterField>
    );
}
