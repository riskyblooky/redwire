import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vitest/config';

// Unit tests (src/**/*.test.ts). Node environment, no DOM: most test pure
// modules; a few render components to static markup with react-dom/server
// (components/reports/__tests__), so .tsx gets the automatic JSX runtime
// (tsconfig's `jsx: preserve` is for Next). A test that needs browser
// globals stubs them itself.
export default defineConfig({
    resolve: {
        alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
    },
    oxc: {
        jsx: { runtime: 'automatic' },
    },
    test: {
        environment: 'node',
        include: ['src/**/*.test.ts'],
    },
});
