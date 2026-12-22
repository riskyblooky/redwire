'use client';

import { readPref, writePref } from '@/lib/prefs';
import { fetchAllPages } from '@/lib/fetch-all';
import { useEditor, EditorContent, ReactRenderer, type Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import { activeLineKey, createActiveLineExtension } from './active-line-extension';
import {
    createCommentHighlightExtension,
    rebuildCommentHighlights,
    type AnchoredThreadLite,
} from './comment-highlight-extension';
import { Markdown, type MarkdownNodeSpec, type MarkdownStorage } from 'tiptap-markdown';
import type { EditorView } from '@tiptap/pm/view';
import Placeholder from '@tiptap/extension-placeholder';
import Link from '@tiptap/extension-link';
import { allowLinkUri, shouldAutoLink } from '@/lib/report-mentions';
import { AuthAwareImage as Image } from './auth-image-node-view';
import { EditorStyles } from './editor-styles';
import TaskList from '@tiptap/extension-task-list';
import TaskItem from '@tiptap/extension-task-item';
import CodeBlockLowlight from '@tiptap/extension-code-block-lowlight';
import { Mermaid } from './mermaid-extension';
import Mention from '@tiptap/extension-mention';
import Underline from '@tiptap/extension-underline';
import Highlight from '@tiptap/extension-highlight';
import TextAlign from '@tiptap/extension-text-align';
import { Color } from '@tiptap/extension-color';
import { TextStyle } from '@tiptap/extension-text-style';
import Subscript from '@tiptap/extension-subscript';
import Superscript from '@tiptap/extension-superscript';
import { Table } from '@tiptap/extension-table';
import { TableRow } from '@tiptap/extension-table-row';
import { TableHeader } from '@tiptap/extension-table-header';
import { TableCell } from '@tiptap/extension-table-cell';
import { SuggestionProps, SuggestionKeyDownProps } from '@tiptap/suggestion';
import tippy, { Instance as TippyInstance } from 'tippy.js';
import { common, createLowlight } from 'lowlight';
import { useState, useEffect, useCallback, useRef } from 'react';
import MentionList, { MentionListRef, MentionSuggestionItem } from './mention-list';
import api, { apiErrorMessage } from '@/lib/api';
import { trackPosition } from '@/lib/editor-position';
import { useAuthStore } from '@/stores/auth-store';

import {
    Bold,
    Italic,
    List as ListIcon,
    ListOrdered,
    Quote,
    Undo,
    Redo,
    Code,
    Heading as HeadingIcon,
    Strikethrough,
    Image as ImageIcon,
    CheckSquare,
    CodeXml,
    ChevronDown,
    Underline as UnderlineIcon,
    Highlighter,
    Palette,
    Subscript as SubIcon,
    Superscript as SupIcon,
    AlignLeft,
    AlignCenter,
    AlignRight,
    AlignJustify,
    Table as TableIcon,
    Trash2,
    Plus,
    Minus,
    Workflow,
    ChevronsUpDown,
    Hash,
    MoreVertical,
    Users,
    Wifi,
    WifiOff,
    Eye,
    Check,
    AlertTriangle,
    Clock,
    Timer,
    Link2,
} from 'lucide-react';
import { ySyncPluginKey } from '@tiptap/y-tiptap';
import Collaboration from '@tiptap/extension-collaboration';
import { useYjsRoom, createCollabCursorExtension } from '@/lib/yjs-room';
import { MarkdownPreview } from './markdown-editor';
import { Button } from '@/components/ui/button';
import { Separator } from '@/components/ui/separator';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from '@/lib/utils';
import { EditorFieldContext } from '@/lib/types';
import { ChatMarkdownStyles } from './chat-markdown';
import { AiAssistantPanel } from './ai-assistant-panel';
import { Spinner } from '@/components/ui/spinner';

// Create lowlight instance with common languages
const lowlight = createLowlight(common);

// @-mention user list, shared by every editor on the page. It expires after
// a few minutes: it used to be kept for the whole session, so a user added
// after the first mention popup couldn't be mentioned until a full reload.
const MENTION_USERS_TTL_MS = 5 * 60_000;
let _cachedUsers: MentionSuggestionItem[] | null = null;
let _cachedAt = 0;
let _fetchPromise: Promise<MentionSuggestionItem[]> | null = null;

async function fetchAllUsers(): Promise<MentionSuggestionItem[]> {
    if (_cachedUsers && Date.now() - _cachedAt < MENTION_USERS_TTL_MS) return _cachedUsers;
    if (_fetchPromise) return _fetchPromise;
    // Every page: a bare request returned the first 100 users.
    _fetchPromise = fetchAllPages<MentionSuggestionItem>('/users').then(rows => {
        _cachedUsers = rows;
        _cachedAt = Date.now();
        _fetchPromise = null;
        return rows;
    }).catch(() => {
        _fetchPromise = null;
        return _cachedUsers ?? [];  // a failed refresh keeps the stale list
    });
    return _fetchPromise;
}

// Mention suggestion config
const mentionSuggestion = {
    items: async ({ query }: { query: string }) => {
        const users = await fetchAllUsers();
        const q = query.toLowerCase();
        return users
            .filter(
                (u) =>
                    u.username.toLowerCase().includes(q) ||
                    (u.full_name && u.full_name.toLowerCase().includes(q))
            )
            .slice(0, 8);
    },
    render: () => {
        let component: ReactRenderer<MentionListRef> | null = null;
        let popup: TippyInstance[] | null = null;

        return {
            onStart: (props: SuggestionProps) => {
                component = new ReactRenderer(MentionList, {
                    props: { items: props.items, command: props.command },
                    editor: props.editor,
                });

                if (!props.clientRect) return;

                popup = tippy('body', {
                    getReferenceClientRect: props.clientRect as () => DOMRect,
                    appendTo: () => document.body,
                    content: component.element,
                    showOnCreate: true,
                    interactive: true,
                    trigger: 'manual',
                    placement: 'bottom-start',
                });
            },
            onUpdate: (props: SuggestionProps) => {
                component?.updateProps({ items: props.items, command: props.command });
                if (popup && props.clientRect) {
                    popup[0].setProps({ getReferenceClientRect: props.clientRect as () => DOMRect });
                }
            },
            onKeyDown: (props: SuggestionKeyDownProps) => {
                if (props.event.key === 'Escape') {
                    popup?.[0]?.hide();
                    return true;
                }
                return component?.ref?.onKeyDown(props) ?? false;
            },
            onExit: () => {
                popup?.[0]?.destroy();
                component?.destroy();
            },
        };
    },
};

/** With `collab`: `autosaved` means the room persists this change itself
 *  (the author's editor auto-saves it), so the host needn't mark its form
 *  dirty. False while offline — then only the host's Save keeps it. */
export interface EditorChangeMeta {
    autosaved?: boolean;
}

interface TiptapEditorProps {
    value: string;
    onChange: (value: string, meta?: EditorChangeMeta) => void;
    placeholder?: string;
    disabled?: boolean;
    minHeight?: string;
    id?: string;
    className?: string;
    fieldContext?: EditorFieldContext;
    /** When provided, paste/drop of image files uploads them via
     *  POST /markdown-images and inserts the resulting URL.
     *  Without it the toolbar image-by-URL dialog still works. */
    engagementId?: string;
    /** 'library': editors with no engagement (templates, intel) upload pasted
     *  images to the shared library scope instead. */
    imageScope?: 'library';
    /** Fixed-height, user-resizable mode: a corner handle drags the whole
     *  editor taller/shorter, and (when the AI panel is open) an inner handle
     *  rebalances the split between the text area and the AI panel without
     *  changing the total height. Used by the inline editor. */
    resizable?: boolean;
    /** Fill the parent's height (flex-1) instead of a fixed/resizable height.
     *  The host controls the box height; the content area scrolls. Used by the
     *  annotation surface so the editor grows to match a taller comments column. */
    fillHeight?: boolean;
    /** Show a left gutter numbering each top-level block, and highlight the
     *  block the cursor is in. Users can toggle it from the toolbar; this only
     *  sets the initial state. */
    lineNumbers?: boolean;
    /** Anchored peer-review comments. When provided (even as an empty array),
     *  the comment-highlight decoration plugin is enabled: each thread's stored
     *  quote is relocated in the doc and painted as a highlight. Decorations
     *  only — never mutates the markdown. Absent → feature fully inert. */
    commentThreads?: AnchoredThreadLite[];
    /** Thread id to render as the "active" highlight (stronger styling). */
    activeCommentId?: string | null;
    /** Called once the editor instance exists (for selection tracking, etc.). */
    onEditorReady?: (editor: Editor) => void;
    /** Clicking a comment highlight → its thread id. */
    onCommentClick?: (threadId: string) => void;
    /** Hovering a comment highlight → its thread id + bounding rect (null on out). */
    onCommentHover?: (threadId: string | null, rect?: DOMRect) => void;
    /** Live co-editing: join the Y.js room at this relay path (e.g.
     *  `field/finding/<id>/impact`). Fixed at mount. The room seeds from the
     *  server's copy and `value` is then only an output. Your edits save
     *  automatically a moment after you stop typing; `onChange` still fires
     *  on every real text change (see EditorChangeMeta). `onAccess` hears
     *  the server's mid-session verdict (false once edit is taken away or
     *  access is revoked), for hosts that show their own editing hints. */
    collab?: {
        path: string;
        onAccess?: (canEdit: boolean) => void;
        /** Answer the server's own save requests (the note room persists on
         *  a server-side debounce as well as the author's autosave). */
        answerSaveRequests?: boolean;
    };
    /** Toolbar timestamp controls: insert `[YYYY-MM-DD HH:MM:SS] `, and a
     *  toggle that prefixes every new line with one (an operator log). */
    timestamps?: boolean;
    /** Show the AI assistant panel (default true). */
    aiPanel?: boolean;
}

/** `[YYYY-MM-DD HH:MM:SS] ` in local time, for note timestamps. */
function fmtTimestamp(): string {
    const d = new Date();
    const p = (n: number) => String(n).padStart(2, '0');
    return `[${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}] `;
}

const MenuBar = ({ editor, showLineNumbers, onToggleLineNumbers, timestamps }: { editor: Editor | null; showLineNumbers?: boolean; onToggleLineNumbers?: () => void; timestamps?: boolean }) => {
    const [linkDialogOpen, setLinkDialogOpen] = useState(false);
    const [imageDialogOpen, setImageDialogOpen] = useState(false);
    const [linkUrl, setLinkUrl] = useState('');
    const [imageUrl, setImageUrl] = useState('');

    // Auto-timestamp mode (with `timestamps`): each new line (Enter) is
    // prefixed with a timestamp. A ref so the keydown listener isn't re-bound.
    const [persistTimestamp, setPersistTimestamp] = useState(false);
    const persistRef = useRef(persistTimestamp);
    persistRef.current = persistTimestamp;
    useEffect(() => {
        if (!editor || !timestamps) return;
        const dom = editor.view?.dom as HTMLElement | undefined;
        if (!dom) return;
        const onKey = (e: KeyboardEvent) => {
            if (persistRef.current && e.key === 'Enter' && !e.shiftKey && !e.ctrlKey && !e.metaKey) {
                // Let the newline commit first, then prefix the fresh line.
                setTimeout(() => editor.chain().insertContent(fmtTimestamp()).run(), 0);
            }
        };
        dom.addEventListener('keydown', onKey);
        return () => dom.removeEventListener('keydown', onKey);
    }, [editor, timestamps]);
    // Lesser-used controls live on a second row, hidden by default. The choice
    // persists so a user who wants the full toolbar keeps it.
    const [showMore, setShowMore] = useState(false);
    useEffect(() => {
        try { if (readPref('redwire_editor_toolbar_more') === '1') setShowMore(true); } catch { /* ignore */ }
    }, []);
    const toggleMore = () => {
        setShowMore((v) => {
            const next = !v;
            try { writePref('redwire_editor_toolbar_more', next ? '1' : '0'); } catch { /* ignore */ }
            return next;
        });
    };

    if (!editor) {
        return null;
    }

    const openLinkDialog = () => {
        const previousUrl = editor.getAttributes('link').href;
        setLinkUrl(previousUrl || '');
        setLinkDialogOpen(true);
    };

    // Clicking the link button while a link is active removes it (toggle off).
    const toggleLink = () => {
        if (editor.isActive('link')) {
            editor.chain().focus().extendMarkRange('link').unsetLink().run();
        } else {
            openLinkDialog();
        }
    };

    const handleSetLink = () => {
        if (linkUrl === '') {
            editor.chain().focus().extendMarkRange('link').unsetLink().run();
        } else {
            editor.chain().focus().extendMarkRange('link').setLink({ href: linkUrl }).run();
        }
        setLinkDialogOpen(false);
        setLinkUrl('');
    };

    const openImageDialog = () => {
        setImageUrl('');
        setImageDialogOpen(true);
    };

    const handleSetImage = () => {
        if (imageUrl) {
            editor.chain().focus().setImage({ src: imageUrl }).run();
        }
        setImageDialogOpen(false);
        setImageUrl('');
    };

    return (
        <>
            <div className="border-b border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                {/* Primary row — common controls (always visible) */}
                <div className="flex flex-wrap items-center gap-1 p-2">
                {/* History */}
                <Button aria-label="Undo"
                    type="button"
                    variant="ghost"
                    size="icon"
                    title="Undo"
                    onClick={() => editor.chain().focus().undo().run()}
                    disabled={!editor.can().chain().focus().undo().run()}
                    className="h-8 w-8 text-slate-400 hover:text-white hover:bg-slate-800"
                >
                    <Undo className="h-4 w-4" />
                </Button>
                <Button aria-label="Redo"
                    type="button"
                    variant="ghost"
                    size="icon"
                    title="Redo"
                    onClick={() => editor.chain().focus().redo().run()}
                    disabled={!editor.can().chain().focus().redo().run()}
                    className="h-8 w-8 text-slate-400 hover:text-white hover:bg-slate-800"
                >
                    <Redo className="h-4 w-4" />
                </Button>

                <Separator orientation="vertical" className="h-6 bg-slate-700 mx-1" />

                {/* Headings */}
                <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                        <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            title="Heading / paragraph"
                            className="h-8 px-2 gap-1 text-slate-400 hover:text-white hover:bg-slate-800"
                        >
                            <HeadingIcon className="h-4 w-4" />
                            <ChevronDown className="h-3 w-3" />
                        </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="start" className="bg-slate-900 border-slate-800 text-slate-300">
                        <DropdownMenuItem onClick={() => editor.chain().focus().toggleHeading({ level: 1 }).run()} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer">
                            Heading 1
                        </DropdownMenuItem>
                        <DropdownMenuItem onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer">
                            Heading 2
                        </DropdownMenuItem>
                        <DropdownMenuItem onClick={() => editor.chain().focus().toggleHeading({ level: 3 }).run()} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer">
                            Heading 3
                        </DropdownMenuItem>
                        <DropdownMenuItem onClick={() => editor.chain().focus().setParagraph().run()} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer">
                            Paragraph
                        </DropdownMenuItem>
                    </DropdownMenuContent>
                </DropdownMenu>

                <Button aria-label="Bold (Ctrl+B)"
                    type="button"
                    variant="ghost"
                    size="icon"
                    title="Bold (Ctrl+B)"
                    onClick={() => editor.chain().focus().toggleBold().run()}
                    className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('bold') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                >
                    <Bold className="h-4 w-4" />
                </Button>
                <Button aria-label="Italic (Ctrl+I)"
                    type="button"
                    variant="ghost"
                    size="icon"
                    title="Italic (Ctrl+I)"
                    onClick={() => editor.chain().focus().toggleItalic().run()}
                    className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('italic') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                >
                    <Italic className="h-4 w-4" />
                </Button>
                <Button aria-label="Inline code"
                    type="button"
                    variant="ghost"
                    size="icon"
                    title="Inline code"
                    onClick={() => editor.chain().focus().toggleCode().run()}
                    className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('code') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                >
                    <Code className="h-4 w-4" />
                </Button>

                <Separator orientation="vertical" className="h-6 bg-slate-700 mx-1" />

                <Button aria-label="Bullet list"
                    type="button"
                    variant="ghost"
                    size="icon"
                    title="Bullet list"
                    onClick={() => editor.chain().focus().toggleBulletList().run()}
                    className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('bulletList') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                >
                    <ListIcon className="h-4 w-4" />
                </Button>
                <Button aria-label="Numbered list"
                    type="button"
                    variant="ghost"
                    size="icon"
                    title="Numbered list"
                    onClick={() => editor.chain().focus().toggleOrderedList().run()}
                    className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('orderedList') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                >
                    <ListOrdered className="h-4 w-4" />
                </Button>

                <Separator orientation="vertical" className="h-6 bg-slate-700 mx-1" />

                <Button aria-label="Insert / edit link"
                    type="button"
                    variant="ghost"
                    size="icon"
                    title="Insert / edit link"
                    onClick={toggleLink}
                    className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('link') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                >
                    <Link2 className="h-4 w-4" />
                </Button>

                <Separator orientation="vertical" className="h-6 bg-slate-700 mx-1" />

                <Button aria-label="Code block"
                    type="button"
                    variant="ghost"
                    size="icon"
                    title="Code block"
                    onClick={() => editor.chain().focus().toggleCodeBlock().run()}
                    className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('codeBlock') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                >
                    <CodeXml className="h-4 w-4" />
                </Button>

                <Button aria-label="Insert image"
                    type="button"
                    variant="ghost"
                    size="icon"
                    title="Insert image"
                    onClick={openImageDialog}
                    className="h-8 w-8 text-slate-400 hover:text-white hover:bg-slate-800"
                >
                    <ImageIcon className="h-4 w-4" />
                </Button>

                {timestamps && (
                    <>
                        <Separator orientation="vertical" className="h-6 bg-slate-700 mx-1" />
                        <Button aria-label="Insert current timestamp"
                            type="button"
                            variant="ghost"
                            size="icon"
                            title="Insert current timestamp"
                            onClick={() => editor.chain().focus().insertContent(fmtTimestamp()).run()}
                            className="h-8 w-8 hover:bg-slate-800 text-slate-400"
                        >
                            <Clock className="h-4 w-4" />
                        </Button>
                        <Button aria-label={persistTimestamp ? 'Auto-timestamp each new line: ON (click to turn off)' : 'Auto-timestamp each new line'}
                            type="button"
                            variant="ghost"
                            size="icon"
                            title={persistTimestamp ? 'Auto-timestamp each new line: ON (click to turn off)' : 'Auto-timestamp each new line'}
                            onClick={() => setPersistTimestamp(p => !p)}
                            className={cn("h-8 w-8 hover:bg-slate-800", persistTimestamp ? 'text-primary bg-primary/10' : 'text-slate-400')}
                        >
                            <Timer className="h-4 w-4" />
                        </Button>
                    </>
                )}

                <div className="flex-1" />

                {/* More — reveal the lesser-used controls */}
                <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    title={showMore ? 'Fewer controls' : 'More formatting'}
                    onClick={toggleMore}
                    className={cn("h-8 px-2 gap-1 hover:bg-slate-800", showMore ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                >
                    <MoreVertical className="h-4 w-4" />
                    <span className="text-[11px] font-medium">{showMore ? 'Less' : 'More'}</span>
                </Button>

                {onToggleLineNumbers && (
                    <>
                        <Separator orientation="vertical" className="h-6 bg-slate-700 mx-1" />
                        <Button aria-label={showLineNumbers ? 'Hide line numbers' : 'Show line numbers'}
                            type="button"
                            variant="ghost"
                            size="icon"
                            title={showLineNumbers ? 'Hide line numbers' : 'Show line numbers'}
                            onClick={onToggleLineNumbers}
                            className={cn("h-8 w-8 hover:bg-slate-800", showLineNumbers ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                        >
                            <Hash className="h-4 w-4" />
                        </Button>
                    </>
                )}
                </div>

                {/* Secondary row — lesser-used controls (toggle with More) */}
                {showMore && (
                <div className="flex flex-wrap items-center gap-1 px-2 pb-2 border-t border-slate-800/60">
                    <Button aria-label="Underline (Ctrl+U)"
                        type="button"
                        variant="ghost"
                        size="icon"
                        title="Underline (Ctrl+U)"
                        onClick={() => editor.chain().focus().toggleUnderline().run()}
                        className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('underline') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                    >
                        <UnderlineIcon className="h-4 w-4" />
                    </Button>
                    <Button aria-label="Strikethrough"
                        type="button"
                        variant="ghost"
                        size="icon"
                        title="Strikethrough"
                        onClick={() => editor.chain().focus().toggleStrike().run()}
                        className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('strike') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                    >
                        <Strikethrough className="h-4 w-4" />
                    </Button>

                    <Separator orientation="vertical" className="h-6 bg-slate-700 mx-1" />

                    {/* Highlight + colour */}
                    <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                            <Button aria-label="Highlight"
                                type="button"
                                variant="ghost"
                                size="icon"
                                className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('highlight') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                                title="Highlight"
                            >
                                <Highlighter className="h-4 w-4" />
                            </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent className="bg-slate-900 border-slate-800 p-2 min-w-0">
                            <div className="flex flex-wrap gap-1.5 max-w-[160px]">
                                {['#fde68a', '#fca5a5', '#86efac', '#93c5fd', '#c4b5fd', '#fdba74', '#f9a8d4'].map(c => (
                                    <button
                                        key={c}
                                        type="button"
                                        onClick={() => editor.chain().focus().toggleHighlight({ color: c }).run()}
                                        className="h-5 w-5 rounded border border-slate-700 hover:scale-110 transition-transform"
                                        style={{ backgroundColor: c }}
                                    />
                                ))}
                                <button
                                    type="button"
                                    onClick={() => editor.chain().focus().unsetHighlight().run()}
                                    className="h-5 w-5 rounded border border-slate-700 bg-slate-800 text-slate-400 flex items-center justify-center text-[10px] hover:bg-slate-700"
                                    title="Clear"
                                >
                                    ×
                                </button>
                            </div>
                        </DropdownMenuContent>
                    </DropdownMenu>
                    <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                            <Button aria-label="Text colour"
                                type="button"
                                variant="ghost"
                                size="icon"
                                className="h-8 w-8 text-slate-400 hover:bg-slate-800"
                                title="Text colour"
                            >
                                <Palette className="h-4 w-4" />
                            </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent className="bg-slate-900 border-slate-800 p-2 min-w-0">
                            <div className="flex flex-wrap gap-1.5 max-w-[160px]">
                                {['#ef4444', '#f97316', '#eab308', '#22c55e', '#3b82f6', '#8b5cf6', '#ec4899', '#ffffff', '#94a3b8'].map(c => (
                                    <button
                                        key={c}
                                        type="button"
                                        onClick={() => editor.chain().focus().setColor(c).run()}
                                        className="h-5 w-5 rounded border border-slate-700 hover:scale-110 transition-transform"
                                        style={{ backgroundColor: c }}
                                    />
                                ))}
                                <button
                                    type="button"
                                    onClick={() => editor.chain().focus().unsetColor().run()}
                                    className="h-5 w-5 rounded border border-slate-700 bg-slate-800 text-slate-400 flex items-center justify-center text-[10px] hover:bg-slate-700"
                                    title="Clear"
                                >
                                    ×
                                </button>
                            </div>
                        </DropdownMenuContent>
                    </DropdownMenu>

                    {/* Subscript / superscript */}
                    <Button aria-label="Subscript"
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => editor.chain().focus().toggleSubscript().run()}
                        className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('subscript') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                        title="Subscript"
                    >
                        <SubIcon className="h-4 w-4" />
                    </Button>
                    <Button aria-label="Superscript"
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => editor.chain().focus().toggleSuperscript().run()}
                        className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('superscript') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                        title="Superscript"
                    >
                        <SupIcon className="h-4 w-4" />
                    </Button>

                    <Separator orientation="vertical" className="h-6 bg-slate-700 mx-1" />

                    {/* Text alignment */}
                    <Button aria-label="Align left"
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => editor.chain().focus().setTextAlign('left').run()}
                        className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive({ textAlign: 'left' }) ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                        title="Align left"
                    >
                        <AlignLeft className="h-4 w-4" />
                    </Button>
                    <Button aria-label="Align center"
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => editor.chain().focus().setTextAlign('center').run()}
                        className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive({ textAlign: 'center' }) ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                        title="Align center"
                    >
                        <AlignCenter className="h-4 w-4" />
                    </Button>
                    <Button aria-label="Align right"
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => editor.chain().focus().setTextAlign('right').run()}
                        className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive({ textAlign: 'right' }) ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                        title="Align right"
                    >
                        <AlignRight className="h-4 w-4" />
                    </Button>
                    <Button aria-label="Justify"
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => editor.chain().focus().setTextAlign('justify').run()}
                        className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive({ textAlign: 'justify' }) ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                        title="Justify"
                    >
                        <AlignJustify className="h-4 w-4" />
                    </Button>

                    <Separator orientation="vertical" className="h-6 bg-slate-700 mx-1" />

                    <Button aria-label="Task list"
                        type="button"
                        variant="ghost"
                        size="icon"
                        title="Task list"
                        onClick={() => editor.chain().focus().toggleTaskList().run()}
                        className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('taskList') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                    >
                        <CheckSquare className="h-4 w-4" />
                    </Button>

                    <Separator orientation="vertical" className="h-6 bg-slate-700 mx-1" />

                    <Button aria-label="Blockquote"
                        type="button"
                        variant="ghost"
                        size="icon"
                        title="Blockquote"
                        onClick={() => editor.chain().focus().toggleBlockquote().run()}
                        className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('blockquote') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                    >
                        <Quote className="h-4 w-4" />
                    </Button>
                    <Button aria-label="Insert Mermaid diagram"
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => editor.chain().focus().insertMermaid().run()}
                        className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('mermaid') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                        title="Insert Mermaid diagram"
                    >
                        <Workflow className="h-4 w-4" />
                    </Button>

                    <Separator orientation="vertical" className="h-6 bg-slate-700 mx-1" />

                    {/* Tables */}
                    <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                            <Button aria-label="Table"
                                type="button"
                                variant="ghost"
                                size="icon"
                                className={cn("h-8 w-8 hover:bg-slate-800", editor.isActive('table') ? 'text-blue-400 bg-slate-800' : 'text-slate-400')}
                                title="Table"
                            >
                                <TableIcon className="h-4 w-4" />
                            </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent className="bg-slate-900 border-slate-800 text-slate-300">
                            <DropdownMenuItem
                                onClick={() => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}
                                className="cursor-pointer focus:bg-slate-800 focus:text-white"
                            >
                                <Plus className="h-3.5 w-3.5 mr-2" /> Insert table (3×3)
                            </DropdownMenuItem>
                            <DropdownMenuItem
                                onClick={() => editor.chain().focus().addColumnAfter().run()}
                                disabled={!editor.isActive('table')}
                                className="cursor-pointer focus:bg-slate-800 focus:text-white"
                            >
                                <Plus className="h-3.5 w-3.5 mr-2" /> Column after
                            </DropdownMenuItem>
                            <DropdownMenuItem
                                onClick={() => editor.chain().focus().deleteColumn().run()}
                                disabled={!editor.isActive('table')}
                                className="cursor-pointer focus:bg-slate-800 focus:text-white"
                            >
                                <Minus className="h-3.5 w-3.5 mr-2" /> Delete column
                            </DropdownMenuItem>
                            <DropdownMenuItem
                                onClick={() => editor.chain().focus().addRowAfter().run()}
                                disabled={!editor.isActive('table')}
                                className="cursor-pointer focus:bg-slate-800 focus:text-white"
                            >
                                <Plus className="h-3.5 w-3.5 mr-2" /> Row after
                            </DropdownMenuItem>
                            <DropdownMenuItem
                                onClick={() => editor.chain().focus().deleteRow().run()}
                                disabled={!editor.isActive('table')}
                                className="cursor-pointer focus:bg-slate-800 focus:text-white"
                            >
                                <Minus className="h-3.5 w-3.5 mr-2" /> Delete row
                            </DropdownMenuItem>
                            <DropdownMenuItem
                                onClick={() => editor.chain().focus().toggleHeaderRow().run()}
                                disabled={!editor.isActive('table')}
                                className="cursor-pointer focus:bg-slate-800 focus:text-white"
                            >
                                Toggle header row
                            </DropdownMenuItem>
                            <DropdownMenuItem
                                onClick={() => editor.chain().focus().deleteTable().run()}
                                disabled={!editor.isActive('table')}
                                className="cursor-pointer focus:bg-slate-800 focus:text-white text-red-400"
                            >
                                <Trash2 className="h-3.5 w-3.5 mr-2" /> Delete table
                            </DropdownMenuItem>
                        </DropdownMenuContent>
                    </DropdownMenu>
                </div>
                )}
            </div>

            {/* Link Dialog */}
            <Dialog open={linkDialogOpen} onOpenChange={setLinkDialogOpen}>
                <DialogContent className="bg-slate-900 border-slate-800 text-white">
                    <DialogHeader>
                        <DialogTitle>Insert Link</DialogTitle>
                        <DialogDescription className="text-slate-400">
                            Enter the URL for the link. Leave empty to remove the link.
                        </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-4 py-4">
                        <div className="space-y-2">
                            <Label htmlFor="link-url" className="text-slate-300">URL</Label>
                            <Input
                                id="link-url"
                                placeholder="https://example.com"
                                value={linkUrl}
                                onChange={(e) => setLinkUrl(e.target.value)}
                                onKeyDown={(e) => {
                                    if (e.key === 'Enter') {
                                        handleSetLink();
                                    }
                                }}
                                className="bg-slate-950 border-slate-700 text-white placeholder:text-slate-500"
                                autoFocus
                            />
                        </div>
                    </div>
                    <DialogFooter>
                        <Button
                            type="button"
                            variant="outline"
                            onClick={() => setLinkDialogOpen(false)}
                            className="border-slate-700 text-slate-300 hover:bg-slate-800"
                        >
                            Cancel
                        </Button>
                        <Button
                            type="button"
                            onClick={handleSetLink}
                        >
                            {linkUrl ? 'Set Link' : 'Remove Link'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            {/* Image Dialog */}
            <Dialog open={imageDialogOpen} onOpenChange={setImageDialogOpen}>
                <DialogContent className="bg-slate-900 border-slate-800 text-white">
                    <DialogHeader>
                        <DialogTitle>Insert Image</DialogTitle>
                        <DialogDescription className="text-slate-400">
                            Enter the URL of the image you want to insert.
                        </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-4 py-4">
                        <div className="space-y-2">
                            <Label htmlFor="image-url" className="text-slate-300">Image URL</Label>
                            <Input
                                id="image-url"
                                placeholder="https://example.com/image.png"
                                value={imageUrl}
                                onChange={(e) => setImageUrl(e.target.value)}
                                onKeyDown={(e) => {
                                    if (e.key === 'Enter') {
                                        handleSetImage();
                                    }
                                }}
                                className="bg-slate-950 border-slate-700 text-white placeholder:text-slate-500"
                                autoFocus
                            />
                        </div>
                    </div>
                    <DialogFooter>
                        <Button
                            type="button"
                            variant="outline"
                            onClick={() => setImageDialogOpen(false)}
                            className="border-slate-700 text-slate-300 hover:bg-slate-800"
                        >
                            Cancel
                        </Button>
                        <Button
                            type="button"
                            onClick={handleSetImage}
                            disabled={!imageUrl}
                        >
                            Insert Image
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </>
    );
};

// tiptap-markdown keeps its API under editor.storage.markdown but doesn't
// declare it on tiptap's Storage.
declare module '@tiptap/core' {
    interface Storage {
        markdown: MarkdownStorage;
    }
}

/**
 * Upload a pasted/dropped image to the markdown-images endpoint and
 * insert an image node at the given position in the editor.
 *
 * The src is the same `/api/markdown-images/{id}` URL we'll persist into
 * the markdown text. The actual rendering goes through AuthImage (in the
 * preview) or the editor's own node-view, both of which fetch the bytes
 * with the user's JWT.
 */
type ImageTarget = { engagementId: string } | { scope: 'library' };

async function uploadAndInsertImage(view: EditorView, editor: Parameters<typeof trackPosition>[0], file: File, pos: number, target: ImageTarget) {
    const tracked = trackPosition(editor, pos);
    const { toast } = await import('sonner');
    let uploadedUrl: string;
    try {
        const fd = new FormData();
        fd.append('file', file);
        if ('engagementId' in target) fd.append('engagement_id', target.engagementId);
        else fd.append('scope', 'library');
        const { data } = await api.post<{ url: string }>('/markdown-images', fd, {
            headers: { 'Content-Type': 'multipart/form-data' },
        });
        uploadedUrl = data.url;
    } catch (err) {
        tracked.current();
        toast.error(apiErrorMessage(err, 'Failed to upload image'));
        return;
    }
    // Uploaded: insert where the drop / paste happened, as that spot is now.
    // An insert failure isn't an upload failure (it used to be reported as one).
    const at = Math.min(tracked.current(), view.state.doc.content.size);
    if (view.isDestroyed) return;
    try {
        const node = view.state.schema.nodes.image.create({ src: uploadedUrl, alt: file.name });
        view.dispatch(view.state.tr.insert(at, node));
    } catch {
        toast.error('The image was uploaded but could not be inserted here; try again');
    }
}

/** True when `text` is a single, whitespace-free http/https/mailto URL — the
 *  shape we treat as "paste a link over the selection" rather than plain text. */
function isLikelyUrl(text: string): boolean {
    const t = text.trim();
    if (!t || /\s/.test(t)) return false;
    try {
        const u = new URL(t);
        return u.protocol === 'http:' || u.protocol === 'https:' || u.protocol === 'mailto:';
    } catch {
        return false;
    }
}

/** Seed the resizable editor's starting height from the caller's minHeight
 *  (e.g. "400px" → 400) so each editor opens at its intended size; falls back
 *  to a sensible default for non-px values like "min(75vh, 720px)". */
function parseInitialEditorHeight(minHeight?: string): number {
    const m = minHeight ? /^(\d+)px$/.exec(minHeight.trim()) : null;
    return m ? Math.max(220, parseInt(m[1], 10)) : 360;
}

export default function TiptapEditor({ value, onChange, placeholder, disabled, minHeight = '300px', id, className, fieldContext, engagementId, imageScope, resizable = true, fillHeight = false, lineNumbers = false, commentThreads, activeCommentId, onEditorReady, onCommentClick, onCommentHover, collab, timestamps = false, aiPanel = true }: TiptapEditorProps) {
    const [, setForceUpdate] = useState(0);
    const [showLineNumbers, setShowLineNumbers] = useState(lineNumbers);
    const showLineNumbersRef = useRef(lineNumbers);
    const currentUsername = useAuthStore((s) => s.user?.username);

    // Anchored peer-review comments (see comment-highlight-extension). Enabled
    // once, at mount, when the caller passes commentThreads. Refs keep the
    // decoration plugin and DOM handlers reading the latest values without
    // re-creating the editor.
    const commentsEnabledRef = useRef(commentThreads !== undefined);
    const commentThreadsRef = useRef<AnchoredThreadLite[]>(commentThreads ?? []);
    const activeCommentRef = useRef<string | null>(activeCommentId ?? null);
    const onCommentClickRef = useRef(onCommentClick);
    const onCommentHoverRef = useRef(onCommentHover);
    commentThreadsRef.current = commentThreads ?? [];
    activeCommentRef.current = activeCommentId ?? null;
    onCommentClickRef.current = onCommentClick;
    onCommentHoverRef.current = onCommentHover;

    // Whole-editor height (corner resize handle). The AI assistant docked below
    // owns its own split. Seeded from minHeight so each editor opens at its
    // intended size; only applied when `resizable`.
    const [editorHeight, setEditorHeight] = useState(() => parseInitialEditorHeight(minHeight));
    const editorHeightRef = useRef(parseInitialEditorHeight(minHeight));
    useEffect(() => { editorHeightRef.current = editorHeight; }, [editorHeight]);
    const dragRef = useRef<{ startY: number; startH: number } | null>(null);
    const editorRef = useRef<Editor | null>(null);

    // Live co-editing (see `collab`). Until the room has real content the doc
    // is a placeholder (the collaboration binding's own empty render fires an
    // update), so onChange stays silent — passing that on would blank the
    // host's field and Save would wipe it. The DB seed doesn't emit; content
    // synced from a peer is reported once (below) so the form matches what's
    // on screen. After that, onChange fires only on real text changes.
    const [collabPath] = useState(() => collab?.path ?? null);
    const [answerSaveRequests] = useState(() => !!collab?.answerSaveRequests);
    const valueRef = useRef(value);
    valueRef.current = value;
    const socketRef = useRef<WebSocket | null>(null);
    const room = useYjsRoom({
        path: collabPath,
        editorRef,
        seed: (ed, content) => { ed.commands.setContent(content, { emitUpdate: false }); },
        autosave: collabPath ? () => editorRef.current?.storage?.markdown?.getMarkdown?.() ?? '' : undefined,
        onRequestSave: answerSaveRequests ? (data) => {
            const ed = editorRef.current;
            const ws = socketRef.current;
            if (ed && ws?.readyState === WebSocket.OPEN) {
                ws.send(JSON.stringify({
                    type: 'save_content',
                    content: ed.storage.markdown?.getMarkdown?.() || '',
                    note_id: data?.note_id,
                }));
            }
        } : undefined,
    });
    socketRef.current = room.socket;
    const collabSourceRef = useRef(room.contentSource);
    collabSourceRef.current = room.contentSource;
    const collabStatusRef = useRef(room.status);
    collabStatusRef.current = room.status;
    const scheduleSave = room.scheduleSave;

    // Where pasted / dropped images go: the engagement, the shared library
    // (templates, intel), or nowhere (e.g. a not-yet-created engagement).
    const imageTarget: ImageTarget | null = engagementId
        ? { engagementId }
        : imageScope === 'library' ? { scope: 'library' } : null;

    const editor = useEditor({

        extensions: [
            StarterKit.configure({
                codeBlock: false, // We'll use CodeBlockLowlight instead
                // StarterKit (v3) brings a default Link: the one configured
                // below is the only one (two would both autolink, and the
                // default refuses rw: mention links).
                link: false,
                // Collaboration brings its own (per-user, CRDT-aware) undo.
                ...(collabPath ? { undoRedo: false as const } : {}),
            }),
            CodeBlockLowlight.configure({
                lowlight,
                HTMLAttributes: {
                    class: 'hljs',
                },
            }),
            Mermaid,
            Markdown.configure({
                html: false,
                transformPastedText: true,
                transformCopiedText: true,
            }),
            Placeholder.configure({
                placeholder: placeholder || 'Start typing…',
            }),
            Link.extend({ inclusive: false }).configure({
                openOnClick: false,
                // Report finding / figure mentions (rw:finding/<id>) are links
                // too; the default check drops unknown schemes.
                isAllowedUri: allowLinkUri,
                // Not {{ engagement.name }} (looks like a domain).
                shouldAutoLink,
                HTMLAttributes: {
                    class: 'text-blue-400 underline hover:text-blue-300 cursor-pointer',
                },
            }),
            Image,
            TaskList,
            TaskItem.configure({
                nested: true,
            }),
            Underline,
            Highlight.configure({ multicolor: true }),
            TextAlign.configure({
                types: ['heading', 'paragraph'],
            }),
            TextStyle,
            Color,
            Subscript,
            Superscript,
            Table.configure({
                resizable: true,
                HTMLAttributes: {
                    class: 'redwire-table',
                },
            }),
            TableRow,
            TableHeader,
            TableCell,
            Mention.configure({
                HTMLAttributes: {
                    class: 'mention',
                },
                suggestion: mentionSuggestion,
                renderText({ node }) {
                    return `@${node.attrs.label ?? node.attrs.id}`;
                },
            }).extend({
                addStorage() {
                    return {
                        markdown: {
                            serialize(state, node) {
                                state.write(`@${node.attrs.label ?? node.attrs.id}`);
                            },
                            parse: {
                                setup(markdownit) {
                                    // Add inline rule: match @username and emit a mention token
                                    markdownit.inline.ruler.push('mention', (state, silent) => {
                                        if (state.src.charAt(state.pos) !== '@') return false;

                                        const tail = state.src.slice(state.pos);
                                        const match = tail.match(/^@(\w+)/);
                                        if (!match) return false;

                                        if (!silent) {
                                            const token = state.push('mention', '', 0);
                                            token.content = match[1];
                                        }
                                        state.pos += match[0].length;
                                        return true;
                                    });

                                    // Render mention tokens as span elements with data attrs
                                    markdownit.renderer.rules.mention = (tokens, idx) => {
                                        const username = tokens[idx].content;
                                        return `<span data-type="mention" data-id="${username}" data-label="${username}" class="mention">@${username}</span>`;
                                    };
                                },
                                updateDOM(element: HTMLElement) {
                                    return {
                                        id: element.getAttribute('data-id'),
                                        label: element.getAttribute('data-label'),
                                    };
                                },
                            },
                        } satisfies MarkdownNodeSpec,
                    };
                },
            }),
            createActiveLineExtension(showLineNumbersRef),
            ...(commentsEnabledRef.current
                ? [createCommentHighlightExtension({
                    getThreads: () => commentThreadsRef.current,
                    getActiveId: () => activeCommentRef.current,
                })]
                : []),
            ...(collabPath
                ? [Collaboration.configure({ document: room.ydoc }), createCollabCursorExtension(room.awareness)]
                : []),
        ],
        content: collabPath ? undefined : value,
        editable: !disabled,
        immediatelyRender: false,
        onUpdate: ({ editor, transaction }) => {
            const markdown = editor.storage.markdown.getMarkdown();
            if (!collabPath) { onChange(markdown); return; }
            if (!collabSourceRef.current) return;
            // A peer's change arrives through y-sync; they save it, not us.
            const remote = !!transaction.getMeta(ySyncPluginKey)?.isChangeOrigin;
            if (!remote) scheduleSave();
            if (markdown === valueRef.current) return;
            onChange(markdown, { autosaved: remote || collabStatusRef.current === 'connected' });
        },
        onSelectionUpdate: () => {
            // Force re-render of MenuBar when selection changes. (The AI panel
            // tracks the selection itself via editor.on('selectionUpdate').)
            setForceUpdate(prev => prev + 1);
        },
        editorProps: {
            attributes: {
                class: 'prose prose-invert max-w-none focus:outline-hidden p-4 min-h-[inherit]',
            },
            // Anchored-comment highlights: forward click/hover on a highlight span
            // to the caller. Inert unless comments are enabled. Returns false so
            // normal editor behaviour (cursor placement, etc.) is preserved.
            handleDOMEvents: {
                click: (_view, event) => {
                    const el = (event.target as HTMLElement)?.closest?.('.rw-comment-highlight[data-thread-id]') as HTMLElement | null;
                    if (el) onCommentClickRef.current?.(el.getAttribute('data-thread-id') || '');
                    return false;
                },
                mouseover: (_view, event) => {
                    const el = (event.target as HTMLElement)?.closest?.('.rw-comment-highlight[data-thread-id]') as HTMLElement | null;
                    if (el) onCommentHoverRef.current?.(el.getAttribute('data-thread-id'), el.getBoundingClientRect());
                    return false;
                },
                mouseout: (_view, event) => {
                    const el = (event.target as HTMLElement)?.closest?.('.rw-comment-highlight[data-thread-id]');
                    if (el) onCommentHoverRef.current?.(null);
                    return false;
                },
            },
            // Drag-and-drop image upload. We swallow the drop event when files
            // are present, upload via /markdown-images, then insert nodes.
            handleDrop: (view, event, _slice, _moved) => {
                const dt = (event as DragEvent).dataTransfer;
                if (!dt || !dt.files || dt.files.length === 0) return false;
                const images = Array.from(dt.files).filter(f => f.type.startsWith('image/'));
                if (images.length === 0) return false;
                if (!imageTarget) {
                    event.preventDefault();
                    import('sonner').then(({ toast }) =>
                        toast.info('Images can be added once this is saved inside an engagement')
                    );
                    return true;
                }
                event.preventDefault();
                const coords = view.posAtCoords({ left: (event as DragEvent).clientX, top: (event as DragEvent).clientY });
                const insertPos = coords?.pos ?? view.state.selection.from;
                images.forEach(f => uploadAndInsertImage(view, editorRef.current, f, insertPos, imageTarget));
                return true;
            },
            // Paste handler (Cmd/Ctrl+V from screenshot tools, etc.)
            handlePaste: (view, event, _slice) => {
                // Paste a URL over highlighted text → turn the selection into a
                // hyperlink pointing at the pasted URL (instead of replacing it).
                const pastedText = (event as ClipboardEvent).clipboardData?.getData('text/plain') ?? '';
                const { from, to, empty } = view.state.selection;
                const linkMark = view.state.schema.marks.link;
                if (!empty && linkMark && isLikelyUrl(pastedText)) {
                    event.preventDefault();
                    const tr = view.state.tr.addMark(from, to, linkMark.create({ href: pastedText.trim() }));
                    view.dispatch(tr.setMeta('preventAutolink', true));
                    return true;
                }

                const items = (event as ClipboardEvent).clipboardData?.items;
                if (!items) return false;
                const images: File[] = [];
                for (let i = 0; i < items.length; i++) {
                    const it = items[i];
                    if (it.kind === 'file' && it.type.startsWith('image/')) {
                        const f = it.getAsFile();
                        if (f) images.push(f);
                    }
                }
                if (images.length === 0) return false;
                if (!imageTarget) {
                    event.preventDefault();
                    import('sonner').then(({ toast }) =>
                        toast.info('Images can be added once this is saved inside an engagement')
                    );
                    return true;
                }
                event.preventDefault();
                const insertPos = view.state.selection.from;
                images.forEach(f => uploadAndInsertImage(view, editorRef.current, f, insertPos, imageTarget));
                return true;
            },
        },
    });

    // Update editor content when value changes externally. (Not in a live
    // room: there the shared doc is the source of truth.)
    useEffect(() => {
        if (!editor || collabPath) return;
        const currentMarkdown = editor.storage.markdown.getMarkdown();
        // Only update if content is actually different (avoids cursor jumping from own edits)
        if (value !== currentMarkdown) {
            editor.commands.setContent(value);
        }
        // collabPath is fixed per editor; re-running on it would overwrite the doc with a stale `value`.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [value, editor]);

    // Keep editorRef in sync
    editorRef.current = editor;

    // In a live room, hold typing until the doc is seeded/synced — text typed
    // into the still-empty doc would stop the server copy from being applied.
    const collabReady = !collabPath || room.contentSource !== null;
    // The room can take edit away mid-session (role removed, account
    // disabled): follow the server, not just the page's own canEdit.
    const serverReadOnly = !!collabPath && (room.serverCanEdit === false || room.revoked);
    useEffect(() => {
        if (editor && collabPath) editor.setEditable(!disabled && collabReady && !serverReadOnly);
    }, [editor, collabPath, disabled, collabReady, serverReadOnly]);
    const onCollabAccessRef = useRef(collab?.onAccess);
    onCollabAccessRef.current = collab?.onAccess;
    useEffect(() => {
        if (collabPath) onCollabAccessRef.current?.(!serverReadOnly);
    }, [collabPath, serverReadOnly]);

    // Joined a room where a peer already had (possibly unsaved) text: report it
    // once so the host form holds what's on screen.
    useEffect(() => {
        if (!editor || room.contentSource !== 'peer') return;
        const markdown = editor.storage.markdown.getMarkdown();
        if (markdown !== valueRef.current) onChange(markdown, { autosaved: true });
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [editor, room.contentSource]);

    // The active-line highlight is a ProseMirror decoration (see
    // createActiveLineExtension) so it survives re-renders instead of flickering.
    // Keep the plugin's enabled flag in sync with the toggle, and nudge a
    // transaction so decorations recompute the moment it changes.
    useEffect(() => {
        showLineNumbersRef.current = showLineNumbers;
        if (editor) {
            editor.view.dispatch(editor.state.tr.setMeta(activeLineKey, Date.now()));
        }
    }, [editor, showLineNumbers]);

    // Hand the editor instance to the caller once (selection tracking, etc.).
    useEffect(() => {
        if (editor && onEditorReady) onEditorReady(editor);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [editor]);

    // Recompute comment highlights when the thread list or active id changes.
    useEffect(() => {
        if (editor && commentsEnabledRef.current) rebuildCommentHighlights(editor);
    }, [editor, commentThreads, activeCommentId]);

    // Corner resize: drag the whole editor taller/shorter.
    const onResizeMove = useCallback((e: MouseEvent) => {
        const d = dragRef.current;
        if (!d) return;
        const dy = e.clientY - d.startY; // drag down = taller
        setEditorHeight(Math.max(260, Math.min(1100, d.startH + dy)));
    }, []);
    const onResizeEnd = useCallback(() => {
        dragRef.current = null;
        window.removeEventListener('mousemove', onResizeMove);
        window.removeEventListener('mouseup', onResizeEnd);
        document.body.style.userSelect = '';
    }, [onResizeMove]);
    const startResize = useCallback((e: React.MouseEvent) => {
        dragRef.current = { startY: e.clientY, startH: editorHeightRef.current };
        window.addEventListener('mousemove', onResizeMove);
        window.addEventListener('mouseup', onResizeEnd);
        document.body.style.userSelect = 'none';
        e.preventDefault();
        e.stopPropagation();
    }, [onResizeMove, onResizeEnd]);

    return (
        <div
            id={id}
            className={cn("flex flex-col border border-slate-800 rounded-lg overflow-hidden bg-slate-950/40", fillHeight && "h-full", className)}
            style={resizable && !fillHeight ? { height: editorHeight } : undefined}
        >
            <MenuBar editor={editor} showLineNumbers={showLineNumbers} onToggleLineNumbers={() => setShowLineNumbers(v => !v)} timestamps={timestamps} />
            {collabPath && (
                <div className="flex shrink-0 items-center justify-end gap-2 border-b border-slate-800/60 px-2 py-0.5 text-[10px]">
                    {room.revoked ? (
                        <span className="flex items-center gap-1 text-red-400" title="Your access was removed. Reload the page.">
                            <AlertTriangle className="h-3 w-3" /> Access removed
                        </span>
                    ) : (disabled || serverReadOnly) && (
                        <span className="flex items-center gap-1 text-slate-400" title={serverReadOnly && !disabled ? "Your edit access was removed. Others' edits still appear live." : "You can't edit this. Others' edits still appear live."}>
                            <Eye className="h-3 w-3" /> Read only
                        </span>
                    )}
                    {room.peerCount > 0 && (
                        <span className="flex items-center gap-1 text-emerald-400" title="Edits appear for everyone as they're typed and save automatically.">
                            <Users className="h-3 w-3" /> {room.peerCount + 1} editing
                        </span>
                    )}
                    {(room.saveState === 'pending' || room.saveState === 'saving') && (
                        <span className="flex items-center gap-1 text-muted-foreground" title="Saving your edits">
                            <Spinner size="xs" /> Saving…
                        </span>
                    )}
                    {room.saveState === 'saved' && (
                        <span className="flex items-center gap-1 text-muted-foreground" title="Your edits are saved">
                            <Check className="h-3 w-3" /> Saved
                        </span>
                    )}
                    {room.saveState === 'error' && (
                        <span className="flex items-center gap-1 text-red-400" title="This couldn't be saved (was it deleted?). Copy your text before leaving.">
                            <AlertTriangle className="h-3 w-3" /> Not saved
                        </span>
                    )}
                    {room.status === 'connected' && (
                        <span className="flex items-center gap-1 text-emerald-400/80" title="Live — others on this page see edits as you type">
                            <Wifi className="h-3 w-3" /> Live
                        </span>
                    )}
                    {room.status === 'connecting' && (
                        <span className="flex items-center gap-1 text-amber-400" title="Connecting…">
                            <Spinner size="xs" />
                        </span>
                    )}
                    {room.status === 'disconnected' && !room.revoked && (
                        <span className="flex items-center gap-1 text-red-400" title="Disconnected — reconnecting. Your text is kept and saves when the connection is back; Save also keeps it.">
                            <WifiOff className="h-3 w-3" /> Offline
                        </span>
                    )}
                </div>
            )}
            <div
                className={cn("relative overflow-y-auto", (resizable || fillHeight) && "flex-1 min-h-0", showLineNumbers && "rw-linenumbers")}
                style={(resizable || fillHeight) ? undefined : { minHeight }}
                onClick={() => editor?.commands.focus()}
            >
                {!collabReady && (value ? (
                    // Instant content: the host already loaded the saved text, so
                    // show it read-only while the room connects (like Notes),
                    // rather than an empty editor behind a spinner.
                    <div className="absolute inset-0 z-10 overflow-y-auto bg-slate-950">
                        <div className="p-4 prose prose-invert max-w-none">
                            <MarkdownPreview value={value} />
                        </div>
                        <div className="pointer-events-none absolute right-3 top-3 flex items-center gap-1.5 rounded-full bg-slate-800/80 px-2 py-0.5 text-[10px] text-slate-400">
                            <Spinner size="xs" /> Syncing…
                        </div>
                    </div>
                ) : (
                    <div className="absolute inset-0 z-10 flex items-center justify-center bg-slate-950/60">
                        <Spinner size="lg" className="text-primary" />
                    </div>
                ))}
                <EditorContent editor={editor} />
            </div>

            {/* AI assistant. Docks below the content; owns its own split. */}
            {aiPanel && (
                <AiAssistantPanel
                    editor={editor}
                    fieldContext={fieldContext}
                    maxHeight={resizable && !fillHeight ? editorHeight - 150 : undefined}
                />
            )}

            {/* Corner grab handle: drag to resize the whole editor vertically. */}
            {resizable && !fillHeight && (
                <div
                    onMouseDown={startResize}
                    title="Drag to resize the editor"
                    className="group/edrag h-3.5 shrink-0 border-t border-slate-800/60 flex items-center justify-end px-1.5 cursor-ns-resize hover:bg-slate-800/40 transition-colors"
                >
                    <ChevronsUpDown className="h-3 w-3 text-slate-600 group-hover/edrag:text-slate-400" />
                </div>
            )}
            <EditorStyles currentUsername={currentUsername} />
            <ChatMarkdownStyles />
        </div>
    );
}
