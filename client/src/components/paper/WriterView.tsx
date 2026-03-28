'use client';

import { useEditor, EditorContent } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import Typography from '@tiptap/extension-typography';
import { useEffect, useRef, useState, useCallback } from 'react';
import { fetchFromApi } from '@/lib/api';
import { useIsDarkMode } from '@/hooks/useDarkMode';

interface WriterViewProps {
    paperId: string;
    noteId?: string;
    onBack: () => void;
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

export function WriterView({ paperId, noteId: initialNoteId, onBack }: WriterViewProps) {
    const { darkMode } = useIsDarkMode();
    const [currentNoteId, setCurrentNoteId] = useState<string | null>(initialNoteId ?? null);
    const [saveStatus, setSaveStatus] = useState<SaveStatus>('idle');
    const [isLoading, setIsLoading] = useState(!!initialNoteId);
    const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    const noteIdRef = useRef<string | null>(initialNoteId ?? null);

    noteIdRef.current = currentNoteId;

    const saveContent = useCallback(async (html: string) => {
        setSaveStatus('saving');
        try {
            if (noteIdRef.current) {
                await fetchFromApi(`/api/paper/note/${noteIdRef.current}`, {
                    method: 'PUT',
                    body: JSON.stringify({ content: html }),
                    headers: { 'Content-Type': 'application/json' },
                });
            } else {
                const created = await fetchFromApi(`/api/paper/note?paper_id=${paperId}`, {
                    method: 'POST',
                    body: JSON.stringify({ content: html }),
                    headers: { 'Content-Type': 'application/json' },
                });
                if (created?.id) {
                    setCurrentNoteId(created.id);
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
                class: 'prose prose-sm max-w-none focus:outline-none min-h-full px-4 py-3',
            },
        },
        onUpdate: ({ editor }) => {
            if (debounceRef.current) clearTimeout(debounceRef.current);
            debounceRef.current = setTimeout(() => {
                saveContent(editor.getHTML());
            }, 1000);
        },
    });

    // Load existing note on mount when noteId is provided
    useEffect(() => {
        if (!initialNoteId) {
            setIsLoading(false);
            return;
        }
        async function loadNote() {
            try {
                const note = await fetchFromApi(`/api/paper/note/${initialNoteId}`);
                if (note?.content) {
                    editor?.commands.setContent(note.content);
                }
            } catch {
                // note may be missing — leave blank
            } finally {
                setIsLoading(false);
            }
        }
        if (editor) {
            loadNote();
        }
    }, [initialNoteId, editor]);

    useEffect(() => {
        return () => {
            if (debounceRef.current) clearTimeout(debounceRef.current);
        };
    }, []);

    const bgClass = darkMode ? 'bg-[#242424] text-[#b4b4b4]' : 'bg-white text-gray-900';
    const borderClass = darkMode ? 'border-stone-700' : 'border-gray-200';
    const btnBaseClass = darkMode ? 'text-stone-300 hover:bg-stone-700' : 'text-gray-600 hover:bg-gray-100';

    if (isLoading) {
        return (
            <div className={`flex items-center justify-center h-full text-sm ${bgClass}`}>
                Loading…
            </div>
        );
    }

    return (
        <div className={`flex flex-col h-full ${bgClass}`}>
            {/* Toolbar */}
            <div className={`flex items-center gap-1 px-3 py-2 border-b ${borderClass} flex-shrink-0`}>
                {/* Back button */}
                <button
                    title="Back to notes list"
                    onClick={onBack}
                    className={`px-2 py-1 text-xs rounded transition-colors mr-2 ${btnBaseClass}`}
                >
                    ← Notes
                </button>

                {/* Format buttons */}
                {TOOLBAR_BUTTONS.map((btn) => (
                    <button
                        key={btn.title}
                        title={btn.title}
                        onMouseDown={(e) => {
                            e.preventDefault();
                            btn.action(editor as ReturnType<typeof useEditor>);
                        }}
                        className={`px-2 py-1 text-xs rounded font-mono transition-colors ${
                            btn.isActive(editor as ReturnType<typeof useEditor>)
                                ? 'bg-blue-500 text-white'
                                : btnBaseClass
                        }`}
                    >
                        {btn.label}
                    </button>
                ))}

                {/* Spacer */}
                <div className="flex-1" />

                {/* Save button + status */}
                <button
                    title="Save"
                    onClick={() => editor && saveContent(editor.getHTML())}
                    className={`px-2 py-1 text-xs rounded transition-colors ${btnBaseClass}`}
                >
                    Save
                </button>
                <span className={`text-xs ml-1 ${darkMode ? 'text-stone-500' : 'text-gray-400'}`}>
                    {saveStatus === 'saving' && 'Saving…'}
                    {saveStatus === 'saved' && 'Saved'}
                    {saveStatus === 'error' && 'Error saving'}
                </span>
            </div>

            {/* Editor */}
            <div className="flex-1 overflow-y-auto">
                <EditorContent editor={editor} className="h-full" />
            </div>
        </div>
    );
}
