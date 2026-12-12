import { describe, expect, it } from 'vitest';
import {
    applyDraftText, cleanDraftOutput, draftApplyModes, draftButtonLabel, draftRequestBody,
    isBlankField, sanitizeAiOutput,
} from '@/lib/ai-draft';

const BEGIN = '<<<REDWIRE_UNTRUSTED_TOOL_DATA_BEGIN>>>';
const END = '<<<REDWIRE_UNTRUSTED_TOOL_DATA_END>>>';

describe('sanitizeAiOutput', () => {
    it('drops echoed data blocks, an unclosed block and stray markers', () => {
        expect(sanitizeAiOutput(`a${BEGIN}{"x":1}${END}b`)).toBe('ab');
        expect(sanitizeAiOutput(`keep${BEGIN}{"partial`)).toBe('keep');
        expect(sanitizeAiOutput(`x${END}y`)).toBe('xy');
    });
});

describe('cleanDraftOutput', () => {
    it('unwraps a fence around the whole answer and trims', () => {
        expect(cleanDraftOutput('```markdown\n1. Log in\n2. Send it\n```')).toBe('1. Log in\n2. Send it');
        expect(cleanDraftOutput('```\nplain\n```')).toBe('plain');
        expect(cleanDraftOutput('  text  \n')).toBe('text');
    });

    it('keeps a fence that is part of the content', () => {
        const md = 'Run:\n\n```bash\nid\n```';
        expect(cleanDraftOutput(md)).toBe(md);
        const two = '```bash\nid\n```\n\nthen\n\n```bash\nwhoami\n```';
        expect(cleanDraftOutput(two)).toBe(two);
    });
});

describe('labels and apply modes', () => {
    it('treats whitespace as empty', () => {
        expect(isBlankField('  \n')).toBe(true);
        expect(isBlankField(undefined)).toBe(true);
        expect(isBlankField('x')).toBe(false);
    });

    it('offers Insert for an empty field and Replace / Append for a filled one', () => {
        expect(draftButtonLabel(true)).toBe('Draft with AI');
        expect(draftButtonLabel(false)).toBe('Redraft');
        expect(draftApplyModes('')).toEqual(['insert']);
        expect(draftApplyModes('Existing')).toEqual(['replace', 'append']);
    });

    it('applies a draft to plain text', () => {
        expect(applyDraftText('', 'New', 'insert')).toBe('New');
        expect(applyDraftText('Old', 'New', 'replace')).toBe('New');
        expect(applyDraftText('Old\n\n', 'New', 'append')).toBe('Old\n\nNew');
        expect(applyDraftText('  ', 'New', 'append')).toBe('New');
    });
});

describe('draftRequestBody', () => {
    it('maps the target to the API shape and drops empty values', () => {
        expect(draftRequestBody(
            { resourceType: 'finding', field: 'impact', resourceId: 'f1', recordContext: { Title: 'T', Blank: ' ', Gone: null } },
            { instruction: '  shorter ', currentText: 'Old impact' },
        )).toEqual({
            resource_type: 'finding', field: 'impact', resource_id: 'f1',
            record_context: { Title: 'T' }, instruction: 'shorter', current_text: 'Old impact',
        });
    });

    it('sends an unsaved report section by engagement and title, without blank text', () => {
        expect(draftRequestBody(
            { resourceType: 'report_section', field: 'content', engagementId: 'e1', sectionTitle: ' Executive Summary ' },
            { instruction: '', currentText: '   ' },
        )).toEqual({ resource_type: 'report_section', field: 'content', engagement_id: 'e1', section_title: 'Executive Summary' });
    });
});
