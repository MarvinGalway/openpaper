'use client';

import { useEditor, EditorContent } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import Typography from '@tiptap/extension-typography';
import { useEffect, useRef, useState, useCallback } from 'react';
import { fetchFromApi } from '@/lib/api';

interface WriterViewProps {
    paperId: string;
}

type SaveStatus = 'idle' | 'saving' | 'saved' | 'error';

const TOOLBAR_BUTTONS = [
    { label: 'B', title: 'Bold', action: (editor: ReturnType<typeof useEditor>) => editor?.chain().focus().toggleBold().run(), isActive: (editor: ReturnType<typeof useEditor>) => editor?.isActive('bold') },
    { label: 'I', title: 'Italic', action: (editor: ReturnType<typeof useEditor>) => editor?.chain().focus().toggleItalic().run(), isActive: (editor: ReturnType<typeof useEditor>) => editor?.isActive('italic') },
    { label: 'H1', title: 'Heading 1', action: (editor: ReturnType<typeof useEditor>) => editor?.chain().focus().toggleHeading({ level: 1 }).run(), isActive: (editor: ReturnType<typeof useEditor>) => editor?.isActive('heading', { level: 1 }) },
    { label: 'H2', title: 'Heading 2', action: (editor: ReturnType<typeof useEditor>) => editor?.chain().focus().toggleHeading({ level: 2 }).run(), isActive: (editor: ReturnType<typeof useEditor>) => editor?.isActive('heading', { level: 2 }) },
    { label: 'H3', title: 'Heading 3', action: (editor: ReturnType<typeof useEditor>) => editor?.chain().focus().toggleHeading({ level: 3 }).run(), isActive: (editor: ReturnType<typeof useEditor>) => editor?.isActive('heading', { level: 3 }) },
    { label: '•', title: 'Bullet list', action: (editor: ReturnType<typeof useEditor>) => editor?.chain().focus().toggleBulletList().run(), isActive: (editor: ReturnType<typeof useEditor>) => editor?.isActive('bulletList') },
    { label: '"', title: 'Blockquote', action: (editor: ReturnType<typeof useEditor>) => editor?.chain().focus().toggleBlockquote().run(), isActive: (editor: ReturnType<typeof useEditor>) => editor?.isActive('blockquote') },
] as const;

export function WriterView({ paperId }: WriterViewProps) {
    const [noteId, setNoteId] = useState<string | null>(null);
    const [saveStatus, setSaveStatus] = useState<SaveStatus>('idle');
    const [isLoading, setIsLoading] = useState(true);
    const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    const noteIdRef = useRef<string | null>(null);

    // Keep ref in sync with state so the debounced callback always sees the latest value
    noteIdRef.current = noteId;

    const saveContent = useCallback(async (html: string) => {
        setSaveStatus('saving');
        try {
            const endpoint = `/api/paper/note?paper_id=${paperId}`;
            const body = JSON.stringify({ content: html });
            const headers = { 'Content-Type': 'application/json' };

            if (noteIdRef.current) {
                await fetchFromApi(endpoint, { method: 'PUT', body, headers });
            } else {
                const created = await fetchFromApi(endpoint, { method: 'POST', body, headers });
                if (created?.id) {
                    setNoteId(created.id);
                }
            }
            setSaveStatus('saved');
        } catch {
            setSaveStatus('error');
        }
    }, [paperId]);

    const editor = useEditor({
        immediatelyRender: false,
        extensions: [StarterKit, Typography],
        content: '',
        editorProps: {
            attributes: {
                class: 'prose prose-invert prose-sm max-w-none focus:outline-none min-h-full px-4 py-3',
            },
        },
        onUpdate: ({ editor }) => {
            if (debounceRef.current) clearTimeout(debounceRef.current);
            debounceRef.current = setTimeout(() => {
                saveContent(editor.getHTML());
            }, 1000);
        },
    });

    // Load existing note on mount
    useEffect(() => {
        async function loadNote() {
            try {
                const note = await fetchFromApi(`/api/paper/note?paper_id=${paperId}`);
                if (note?.id) {
                    setNoteId(note.id);
                    editor?.commands.setContent(note.content ?? '');
                }
            } catch {
                // 404 = no note yet — that's fine
            } finally {
                setIsLoading(false);
            }
        }
        if (editor) {
            loadNote();
        }
    }, [paperId, editor]);

    // Cleanup debounce on unmount
    useEffect(() => {
        return () => {
            if (debounceRef.current) clearTimeout(debounceRef.current);
        };
    }, []);

    if (isLoading) {
        return (
            <div className="flex items-center justify-center h-full text-muted-foreground text-sm">
                Loading…
            </div>
        );
    }

    return (
        <div className="flex flex-col h-full bg-stone-900">
            {/* Toolbar */}
            <div className="flex items-center gap-1 px-3 py-2 border-b border-stone-700 flex-shrink-0">
                {TOOLBAR_BUTTONS.map((btn) => (
                    <button
                        key={btn.title}
                        title={btn.title}
                        onMouseDown={(e) => {
                            e.preventDefault();
                            btn.action(editor);
                        }}
                        className={`px-2 py-1 text-xs rounded font-mono transition-colors ${
                            btn.isActive(editor)
                                ? 'bg-blue-500 text-white'
                                : 'text-stone-300 hover:bg-stone-700'
                        }`}
                    >
                        {btn.label}
                    </button>
                ))}
                <div className="ml-auto text-xs text-stone-500">
                    {saveStatus === 'saving' && 'Saving…'}
                    {saveStatus === 'saved' && 'Saved'}
                    {saveStatus === 'error' && 'Error saving'}
                </div>
            </div>

            {/* Editor */}
            <div className="flex-1 overflow-y-auto text-stone-100">
                <EditorContent editor={editor} className="h-full" />
            </div>
        </div>
    );
}
