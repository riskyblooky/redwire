import { describe, expect, it } from 'vitest';
import { typeSelectOptions } from '../type-style';

const names = ['Exploitation', 'Post Exploitation', 'Web Application'];

describe('typeSelectOptions', () => {
    it('selects the configured type a legacy spelling matches', () => {
        expect(typeSelectOptions(names, 'POST_EXPLOITATION')).toEqual({ options: names, value: 'Post Exploitation' });
        expect(typeSelectOptions(names, 'exploitation')).toEqual({ options: names, value: 'Exploitation' });
    });
    it('keeps an unconfigured value as an extra option', () => {
        expect(typeSelectOptions(names, 'API Security')).toEqual({ options: [...names, 'API Security'], value: 'API Security' });
    });
    it('leaves an empty value empty', () => {
        expect(typeSelectOptions(names, '')).toEqual({ options: names, value: '' });
        expect(typeSelectOptions(names, null)).toEqual({ options: names, value: '' });
    });
});
