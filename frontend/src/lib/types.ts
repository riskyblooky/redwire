/**
 * Context passed to the in-editor AI assistant (the "Ask AI" panel in the
 * markdown editor). `resourceType`/`fieldName` label what is being edited;
 * `entityContext` is an optional bag of read-only facts about the record
 * (title, severity, CVSS, status, …) that the backend renders into the AI
 * system prompt so suggestions are grounded in the actual record. Values are
 * plain scalars; empties are dropped before sending.
 */
export interface EditorFieldContext {
    resourceType: string;
    fieldName: string;
    entityContext?: Record<string, string | number | null | undefined>;
    /** Set on fields that offer Draft with AI (POST /ai/draft). */
    draft?: AiDraftTarget;
}

/** The record types POST /ai/draft drafts (schemas/ai.py DraftResourceType). */
export type AiDraftResourceType =
    | 'finding' | 'testcase' | 'finding_template' | 'testcase_template'
    | 'report_section' | 'report_layout_template_section' | 'runbook_template' | 'engagement';

/**
 * What Draft with AI drafts. The backend loads the saved record by
 * `resourceId` under its own GET's view check (the section for
 * report_section, the layout template for report_layout_template_section);
 * a new record has none and sends `recordContext`, the unsaved form values.
 */
export interface AiDraftTarget {
    resourceType: AiDraftResourceType;
    /** The column: description, steps_to_reproduce, content, … */
    field: string;
    resourceId?: string;
    /** An unsaved report section's engagement. */
    engagementId?: string;
    /** The section being drafted (report and layout-template sections). */
    sectionTitle?: string;
    recordContext?: Record<string, string | number | null | undefined>;
}

// User types
export enum UserRole {
    ADMIN = 'admin',
    READ_ONLY_ADMIN = 'read_only_admin',
    TEAM_LEAD = 'team_lead',
    OPERATOR = 'operator',
    READ_ONLY = 'read_only',
}

export type ThemePreference = 'purple' | 'crimson' | 'blue' | 'emerald' | 'amber' | 'custom';
export type ThemePalette = 'aurora' | 'operator' | 'half-dark' | 'light';

/** A group as a user row lists it (schemas/rbac.py GroupResponse). */
export interface UserGroupRef {
    id: string;
    name: string;
    description?: string | null;
}

export interface User {
    id: string;
    username: string;
    email: string;
    full_name?: string | null;
    profile_photo?: string | null;
    role: UserRole;
    is_active: boolean;
    totp_enabled?: boolean;
    // Count of un-consumed 2FA recovery codes. Settings UI warns when
    // this gets low. GHSA-vm6w-9wm5-q367 follow-up.
    recovery_codes_remaining?: number;
    auth_provider?: string;
    must_change_password?: boolean;
    created_at: string;
    last_login?: string | null;
    last_active?: string | null;
    theme_preference?: ThemePreference;
    theme_palette?: ThemePalette;
    theme_accent_custom?: string | null;
    /** Permission groups the user belongs to (schemas/rbac.py GroupResponse). */
    groups?: UserGroupRef[];
    /** What the role grants with no group or assignment, computed by the
     *  backend from the helpers it enforces. Gate on these (or on a
     *  permission), never on `role`. */
    holds_every_global_permission?: boolean;
    /** Every admin page, including the admin-only LDAP/SAML/SMTP settings. */
    reads_admin_settings?: boolean;
    sees_every_engagement?: boolean;
    writes_every_engagement?: boolean;
}

// Client types
export interface ClientType {
    id: string;
    name: string;
    description?: string;
    color: string;
    is_system: boolean;
    sort_order: number;
}

export interface Client {
    custom_fields?: Record<string, unknown>;
    id: string;
    name: string;
    description?: string;
    client_type_id?: string;
    client_type?: ClientType;
    parent_id?: string;
    sort_order: number;
    contact_name?: string;
    contact_email?: string;
    notes?: string;
    created_at: string;
    updated_at: string;
    created_by?: string;
    engagement_count: number;
    children?: Client[];
}

// Finding types
export enum Severity {
    CRITICAL = 'CRITICAL',
    HIGH = 'HIGH',
    MEDIUM = 'MEDIUM',
    LOW = 'LOW',
    INFO = 'INFO',
}

// Asset types

export interface AssetPort {
    id: string;
    asset_id: string;
    port_number: number;
    protocol: 'TCP' | 'UDP';
    service_name?: string;
    state: 'OPEN' | 'CLOSED' | 'FILTERED';
    version?: string;
}

export interface Asset {
    custom_fields?: Record<string, unknown>;
    id: string;
    engagement_id: string;
    /** Set by the global list (GET /<list>) for its Engagement / Client columns. */
    engagement_name?: string | null;
    client_id?: string | null;
    client_name?: string | null;
    name: string;
    asset_type: string;
    identifier: string;
    description?: string;
    notes?: string;
    is_pwned: boolean;
    is_scanned: boolean;
    in_scope: boolean;
    created_at: string;
    updated_at: string;
    created_by: string;
    updated_by?: string;
    created_by_username?: string;
    created_by_full_name?: string;
    created_by_profile_photo?: string;
    unresolved_thread_count?: number;
    cleanup_artifacts?: AssetLinkedCleanupArtifact[];
    vault_items?: AssetLinkedVaultItem[];
    testcases?: { id: string; title: string; category: string }[];
    ports?: AssetPort[];
}

/** A cleanup artifact linked to an asset (schemas/asset.py LinkedCleanupArtifactResponse). */
export interface AssetLinkedCleanupArtifact {
    id: string;
    title: string;
    artifact_type: string;
    status: string;
}

/** A vault item linked to an asset (schemas/asset.py LinkedVaultItemResponse). */
export interface AssetLinkedVaultItem {
    id: string;
    name: string;
    item_type: string;
}

// Evidence types
export interface Evidence {
    id: string;
    finding_id?: string;
    testcase_id?: string;
    engagement_id?: string;
    filename: string;
    original_filename: string;
    file_size: number;
    mime_type?: string;
    description?: string;
    include_in_report: boolean;
    classification_level?: string | null;
    classification_suffix?: string | null;
    created_at: string;
    updated_at: string;
    created_by: string;
    created_by_username?: string;
    created_by_full_name?: string;
    created_by_profile_photo?: string;
    updated_by?: string;
    unresolved_thread_count?: number;
    finding_title?: string;
    testcase_title?: string;
    finding_status?: string;
    /** Its report record when the file is a report (engagement evidence list). */
    report_id?: string | null;
}

// Test Case types

// Activity Log types

// Registration Code types
export interface RegistrationCode {
    id: string;
    code: string;
    label?: string;
    max_uses: number;
    used_count: number;
    expires_at?: string;
    created_at: string;
    created_by: string;
    is_active: boolean;
}

// Report Layout types
/** The four section kinds from before blocks. Still returned (null for the
 *  new kinds) and derived by the server from `block_type`; read
 *  `block_type` instead. */
export const SectionType = {
    TEXT: 'text',
    FINDINGS: 'findings',
    TESTCASES: 'testcases',
    CLEANUP_ARTIFACTS: 'cleanup_artifacts',
} as const;

export type SectionType = typeof SectionType[keyof typeof SectionType];

/** A layout block (docs/report-engine-weasyprint.md 9.1): its kind and
 *  options come from GET /report-blocks (lib/hooks/use-report-blocks.ts). */
export interface ReportSection {
    id: string;
    block_type: string;
    section_type?: SectionType | null;
    title: string;
    content: string;
    sort_order: number;
    /** Only the options that differ from the kind's defaults. */
    options?: Record<string, unknown> | null;
    content_ref_id?: string | null;
    classification_level?: string | null;
    classification_suffix?: string | null;
    page_break_before?: boolean | null;
}

/** Layout-wide choices. */
export interface LayoutSettings {
    kind?: 'report' | 'letter';
    number_headings?: boolean;
    default_theme_id?: string | null;
    /** The cover's title / subtitle for this layout, over the theme's
     *  (report variables allowed); null or empty: the theme's. */
    cover_title?: string | null;
    cover_subtitle?: string | null;
}

export interface ReportLayout {
    id: string;
    name: string;
    engagement_id: string;
    is_default: boolean;
    settings?: LayoutSettings | null;
    sections: ReportSection[];
    created_at: string;
    updated_at: string;
    created_by?: string;
    updated_by?: string;
}

export type ReportLayoutTemplateSection = ReportSection;

export interface ReportLayoutTemplate {
    id: string;
    name: string;
    description?: string;
    settings?: LayoutSettings | null;
    /** Seeded starting layouts: found by slug, can't be deleted (409). */
    slug?: string | null;
    is_system?: boolean;
    /** Engagement types this template is the starting layout for. */
    engagement_types?: string[] | null;
    sections: ReportLayoutTemplateSection[];
    created_at: string;
    updated_at: string;
    created_by?: string;
    updated_by?: string;
}

/** Library item review state (finding / test case templates, runbooks). */
export type TemplateStatus = 'DRAFT' | 'SUBMITTED' | 'PUBLISHED' | 'ARCHIVED';

/** A record linked from infra / intel items. */
export interface LinkedEntity {
    id: string;
    title: string;
    type: 'finding' | 'testcase' | 'note';
}
