import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { filenameFromDisposition } from '../download';

describe('filenameFromDisposition', () => {
    it('reads quoted, bare and RFC 5987 filenames, else the fallback', () => {
        expect(filenameFromDisposition('attachment; filename="Acme Q3.zip"', 'x.zip')).toBe('Acme Q3.zip');
        expect(filenameFromDisposition('attachment; filename=report.pdf', 'x')).toBe('report.pdf');
        expect(filenameFromDisposition("attachment; filename*=UTF-8''r%C3%A9sum%C3%A9.pdf", 'x')).toBe('résumé.pdf');
        expect(filenameFromDisposition(undefined, 'fallback.zip')).toBe('fallback.zip');
    });
});

describe('downloads go through lib/download', () => {
    it('no component builds its own download anchor', () => {
        const root = join(__dirname, '..', '..');
        const bad: string[] = [];
        const walk = (dir: string) => {
            for (const name of readdirSync(dir)) {
                const p = join(dir, name);
                if (statSync(p).isDirectory()) { if (name !== '__tests__' && name !== 'node_modules') walk(p); continue; }
                if (!/\.tsx?$/.test(name) || p.endsWith(join('lib', 'download.ts'))) continue;
                if (readFileSync(p, 'utf8').includes("createElement('a')")) bad.push(p.slice(root.length + 1));
            }
        };
        walk(root);
        expect(bad).toEqual([]);
    });
});
