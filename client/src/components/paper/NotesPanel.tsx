'use client';

import { useEffect, useState, useCallback } from 'react';
import { fetchFromApi } from '@/lib/api';
import { useIsDarkMode } from '@/hooks/useDarkMode';

interface NoteItem {
    id: string;
    content: string;
    created_at: string;
    updated_at: string;
}

interface NotesPanelProps {
    paperId: string;
    onEdit: (noteId: string) => void;
    onNew: () => void;
}

function extractFirstLine(html: string): string {
    const safe = html ?? '';
    const text = safe.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
    const firstLine = text.split('\n')[0] ?? text;
    return firstLine.length > 60 ? firstLine.slice(0, 60) + '…' : firstLine || 'Untitled';
}

function formatDate(iso: string): string {
    const d = new Date(iso);
    return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

export function NotesPanel({ paperId, onEdit, onNew }: NotesPanelProps) {
    const { darkMode } = useIsDarkMode();
    const [notes, setNotes] = useState<NoteItem[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [deletingId, setDeletingId] = useState<string | null>(null);
    const [deleteErrorId, setDeleteErrorId] = useState<string | null>(null);

    const loadNotes = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            const data = await fetchFromApi(`/api/paper/notes?paper_id=${paperId}`);
            setNotes(data?.notes ?? []);
        } catch {
            setError('Could not load notes');
        } finally {
            setLoading(false);
        }
    }, [paperId]);

    useEffect(() => {
        loadNotes();
    }, [loadNotes]);

    const handleDelete = async (noteId: string) => {
        try {
            await fetchFromApi(`/api/paper/note/${noteId}`, { method: 'DELETE' });
            setNotes((prev) => prev.filter((n) => n.id !== noteId));
            setDeletingId(null);
        } catch {
            setDeleteErrorId(noteId);
            setDeletingId(null);
        }
    };

    const bgClass = darkMode ? 'bg-[#242424] text-[#b4b4b4]' : 'bg-white text-gray-900';
    const cardClass = darkMode
        ? 'bg-stone-800 border border-stone-700 rounded-lg p-3'
        : 'bg-gray-50 border border-gray-200 rounded-lg p-3';
    const headerBorderClass = darkMode ? 'border-stone-700' : 'border-gray-200';
    const btnClass = darkMode
        ? 'text-xs px-2 py-1 rounded bg-stone-700 hover:bg-stone-600 text-stone-200 transition-colors'
        : 'text-xs px-2 py-1 rounded bg-gray-100 hover:bg-gray-200 text-gray-700 transition-colors';
    const iconBtnClass = darkMode
        ? 'text-xs px-1.5 py-0.5 rounded hover:bg-stone-700 text-stone-400 transition-colors'
        : 'text-xs px-1.5 py-0.5 rounded hover:bg-gray-100 text-gray-500 transition-colors';

    return (
        <div className={`flex flex-col h-full ${bgClass}`}>
            {/* Header */}
            <div className={`flex items-center justify-between px-4 py-3 border-b ${headerBorderClass} flex-shrink-0`}>
                <span className="text-sm font-semibold">Notes</span>
                <button onClick={onNew} className={btnClass}>
                    + New
                </button>
            </div>

            {/* Body */}
            <div className="flex-1 overflow-y-auto p-3 space-y-2">
                {loading && (
                    <>
                        {[1, 2].map((i) => (
                            <div
                                key={i}
                                className={`${cardClass} animate-pulse h-14 opacity-50`}
                            />
                        ))}
                    </>
                )}

                {!loading && error && (
                    <div className="text-center text-sm py-8 space-y-2">
                        <p className={darkMode ? 'text-stone-400' : 'text-gray-500'}>{error}</p>
                        <button onClick={loadNotes} className={btnClass}>
                            Retry
                        </button>
                    </div>
                )}

                {!loading && !error && notes.length === 0 && (
                    <div className={`text-center text-sm py-8 ${darkMode ? 'text-stone-500' : 'text-gray-400'}`}>
                        No notes yet. Click + New to start.
                    </div>
                )}

                {!loading && !error && notes.map((note) => (
                    <div key={note.id} className={`${cardClass} group`}>
                        <div className="flex items-start justify-between gap-2">
                            <button
                                onClick={() => onEdit(note.id)}
                                className="flex-1 text-left min-w-0"
                            >
                                <p className="text-sm truncate">
                                    {extractFirstLine(note.content)}
                                </p>
                                <p className={`text-xs mt-1 ${darkMode ? 'text-stone-500' : 'text-gray-400'}`}>
                                    {formatDate(note.created_at)}
                                </p>
                            </button>

                            {/* Action buttons */}
                            <div className="flex items-center gap-1 flex-shrink-0 opacity-0 group-hover:opacity-100 transition-opacity">
                                <button
                                    title="Edit"
                                    onClick={() => onEdit(note.id)}
                                    className={iconBtnClass}
                                >
                                    ✏
                                </button>

                                {deletingId === note.id ? (
                                    <span className="flex items-center gap-1 text-xs">
                                        <span className={darkMode ? 'text-stone-400' : 'text-gray-500'}>Delete?</span>
                                        <button
                                            onClick={() => handleDelete(note.id)}
                                            className="text-red-500 hover:text-red-400 px-1"
                                        >
                                            Yes
                                        </button>
                                        <button
                                            onClick={() => setDeletingId(null)}
                                            className={iconBtnClass}
                                        >
                                            No
                                        </button>
                                    </span>
                                ) : (
                                    <button
                                        title="Delete"
                                        onClick={() => { setDeletingId(note.id); setDeleteErrorId(null); }}
                                        className={iconBtnClass}
                                    >
                                        🗑
                                    </button>
                                )}
                            </div>
                        </div>

                        {deleteErrorId === note.id && (
                            <p className="text-xs text-red-500 mt-1">Could not delete</p>
                        )}
                    </div>
                ))}
            </div>
        </div>
    );
}
