import type { CSSProperties } from 'react';
import {
    AppWindow, ArrowUpCircle, Box, Circle, Flag, Globe, Layout, Link as LinkIcon, Monitor,
    Network as NetworkIcon, Radar, Server, Target, Zap, type LucideIcon,
} from 'lucide-react';

/** Admin-configurable types (asset types, test case categories, ...) are
 *  stored by their configured name ("IP Address"). Older records and tools
 *  spell them IP_ADDRESS / ip-address; the backend canonicalises on write
 *  (utils/asset_types.py). Matching is case- and separator-insensitive. */
export function typeKey(name: string | null | undefined): string {
    return (name || '').trim().toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_|_$/g, '');
}

/**
 * Options for a select over configured type names, keeping the current
 * value usable: a stored value that matches a configured type under typeKey
 * ("EXPLOITATION" vs "Exploitation") selects that type; one that matches
 * none is kept as an extra option so opening an old record doesn't clear it.
 * Returns the options and the value to show.
 */
export function typeSelectOptions(names: string[], current: string | null | undefined): { options: string[]; value: string } {
    const raw = (current || '').trim();
    if (!raw) return { options: names, value: '' };
    const match = names.find((n) => typeKey(n) === typeKey(raw));
    return match ? { options: names, value: match } : { options: [...names, raw], value: raw };
}

/** Fallback colour for a value no configured type matches (slate-500). */
export const TYPE_FALLBACK_HEX = '#64748b';

/** Badge colours from a configured type's hex colour: tinted fill, coloured
 *  text and border. The hex is user data, like a tag colour. */
export function typeBadgeStyle(hex: string | null | undefined): CSSProperties {
    const c = hex || TYPE_FALLBACK_HEX;
    return { backgroundColor: `${c}1a`, color: c, borderColor: `${c}33` };
}

/** Icons for the default asset types; anything else gets Box. */
const ASSET_TYPE_ICONS: Record<string, LucideIcon> = {
    IP_ADDRESS: Target, DOMAIN: Globe, URL: LinkIcon, APPLICATION: AppWindow,
    SERVER: Monitor, NETWORK: NetworkIcon, OTHER: Server,
};
export function assetTypeIcon(name: string | null | undefined): LucideIcon {
    return ASSET_TYPE_ICONS[typeKey(name)] || Box;
}

/** Icons for the default test case categories; anything else gets Circle. */
const TESTCASE_CATEGORY_ICONS: Record<string, LucideIcon> = {
    RECONNAISSANCE: Globe, RECON: Globe, SCANNING: Radar, EXPLOITATION: Zap,
    POST_EXPLOITATION: Flag, PRIVILEGE_ESCALATION: ArrowUpCircle, PRIV_ESC: ArrowUpCircle,
    WEB_APPLICATION: Layout, WEB: Layout,
};
export function testcaseCategoryIcon(name: string | null | undefined): LucideIcon {
    return TESTCASE_CATEGORY_ICONS[typeKey(name)] || Circle;
}
