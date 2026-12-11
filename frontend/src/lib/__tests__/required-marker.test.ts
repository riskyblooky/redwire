import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * Required fields are marked one way everywhere: a plain ` *` after the
 * label text, in the label's own colour (`<Label>Name *</Label>`, or
 * `{def.required && ' *'}` for a conditional one); a field without it is
 * optional, so "(optional)" isn't written either. These guards catch the
 * retired styles: a red-coloured asterisk span, and "(required)" /
 * "(optional)" text in a label or a toggle's caption.
 */
const src = join(__dirname, '..', '..');

function tsxFiles(): string[] {
    const out: string[] = [];
    const walk = (dir: string) => {
        for (const name of readdirSync(dir)) {
            const p = join(dir, name);
            if (statSync(p).isDirectory()) { if (name !== '__tests__') walk(p); continue; }
            if (name.endsWith('.tsx')) out.push(p);
        }
    };
    walk(join(src, 'app'));
    walk(join(src, 'components'));
    return out;
}

const lineOf = (s: string, i: number) => s.slice(0, i).split('\n').length;
const rel = (p: string) => p.slice(src.length + 1);

describe('required-field markers', () => {
    it('no red-coloured asterisk spans', () => {
        const bad: string[] = [];
        const re = /<span\b[^>]*className="[^"]*\btext-(?:red|rose|destructive)\b[^"]*"[^>]*>\s*\*\s*<\/span>/g;
        for (const p of tsxFiles()) {
            const s = readFileSync(p, 'utf8');
            for (const m of s.matchAll(re)) bad.push(`${rel(p)}:${lineOf(s, m.index!)}`);
        }
        expect(bad).toEqual([]);
    });

    it('no "(required)" text inside a label', () => {
        const bad: string[] = [];
        const re = /<(Label|label)\b[^>]*>([\s\S]*?)<\/\1>/g;
        for (const p of tsxFiles()) {
            const s = readFileSync(p, 'utf8');
            for (const m of s.matchAll(re)) {
                if (/\(required\)/i.test(m[2])) bad.push(`${rel(p)}:${lineOf(s, m.index!)}`);
            }
        }
        expect(bad).toEqual([]);
    });

    it('no "(optional)" text outside a placeholder', () => {
        // Placeholders ("Description (optional)") are hints inside an empty
        // input, not labels; anything else shown as text is a label.
        const bad: string[] = [];
        for (const p of tsxFiles()) {
            const s = readFileSync(p, 'utf8');
            for (const m of s.matchAll(/\(optional\)/gi)) {
                const line = s.slice(s.lastIndexOf('\n', m.index!) + 1, s.indexOf('\n', m.index!));
                if (/placeholder=|^\s*(\/\/|\*|\{\/\*)/.test(line)) continue;
                bad.push(`${rel(p)}:${lineOf(s, m.index!)}`);
            }
        }
        expect(bad).toEqual([]);
    });
});
