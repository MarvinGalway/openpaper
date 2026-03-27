"use client"

import { useEffect, useRef, useState } from "react"
import {
    Dialog,
    DialogContent,
    DialogHeader,
    DialogTitle,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { fetchStreamFromApi } from "@/lib/api"

interface LogEntry {
    status: "IMPORTED" | "SKIPPED" | "FAILED"
    filename: string
    reason?: string
}

interface DoneSummary {
    imported: number
    skipped: number
    failed: number
}

type Phase = "idle" | "running" | "done"

const END_DELIMITER = "END_OF_STREAM"

function LogEntryRow({ entry }: { entry: LogEntry }) {
    return (
        <div className="py-1.5 border-b border-border/40 last:border-0">
            <p className="text-sm font-medium truncate">{entry.filename}</p>
            <p className="text-xs mt-0.5">
                {entry.status === "IMPORTED" && (
                    <span className="text-green-600 dark:text-green-400">✓ Imported</span>
                )}
                {entry.status === "SKIPPED" && (
                    <span className="text-muted-foreground">— Skipped</span>
                )}
                {entry.status === "FAILED" && (
                    <span className="text-red-600 dark:text-red-400">✗ Failed</span>
                )}
                {entry.reason && (
                    <span className="text-muted-foreground"> · {entry.reason}</span>
                )}
            </p>
        </div>
    )
}

export function ZoteroImportDialog({
    open,
    onOpenChange,
}: {
    open: boolean
    onOpenChange: (open: boolean) => void
}) {
    const [directory, setDirectory] = useState("~/Zotero/storage")
    const [phase, setPhase] = useState<Phase>("idle")
    const [entries, setEntries] = useState<LogEntry[]>([])
    const [summary, setSummary] = useState<DoneSummary | null>(null)
    const logRef = useRef<HTMLDivElement>(null)

    useEffect(() => {
        if (logRef.current) {
            logRef.current.scrollTop = logRef.current.scrollHeight
        }
    }, [entries.length])

    const handleClose = () => {
        if (phase === "running") return
        setPhase("idle")
        setEntries([])
        setSummary(null)
        setDirectory("~/Zotero/storage")
        onOpenChange(false)
    }

    const handleStart = async () => {
        setPhase("running")
        setEntries([])
        setSummary(null)

        try {
            const stream = await fetchStreamFromApi("/api/paper/upload/import-zotero", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ directory }),
            })

            const reader = stream.getReader()
            const decoder = new TextDecoder()
            let buffer = ""

            try {
                while (true) {
                    const { done, value } = await reader.read()
                    if (done) break

                    buffer += decoder.decode(value, { stream: true })
                    const parts = buffer.split(END_DELIMITER)
                    buffer = parts.pop() || ""

                    for (const part of parts) {
                        if (!part.trim()) continue
                        try {
                            const event = JSON.parse(part.trim())
                            if (event.status === "DONE") {
                                setSummary({
                                    imported: event.imported,
                                    skipped: event.skipped,
                                    failed: event.failed,
                                })
                                setPhase("done")
                            } else {
                                setEntries(prev => [...prev, event as LogEntry])
                            }
                        } catch {
                            // ignore malformed events
                        }
                    }
                }
            } finally {
                try {
                    reader.releaseLock()
                } catch (lockError) {
                    console.warn("Error releasing reader lock:", lockError)
                }
            }
        } catch (err) {
            setPhase("done")
            setSummary(null)
        }
    }

    return (
        <Dialog open={open} onOpenChange={handleClose}>
            <DialogContent className="sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>Import from Zotero</DialogTitle>
                </DialogHeader>

                <div className="space-y-4">
                    <div className="space-y-1.5">
                        <Label htmlFor="zotero-dir">Zotero storage directory</Label>
                        <Input
                            id="zotero-dir"
                            value={directory}
                            onChange={e => setDirectory(e.target.value)}
                            disabled={phase !== "idle"}
                            placeholder="~/Zotero/storage"
                        />
                    </div>

                    {(phase === "running" || phase === "done") && (
                        <div
                            ref={logRef}
                            className="h-64 overflow-y-auto rounded-md border bg-muted/30 p-3 space-y-0"
                        >
                            {entries.length === 0 && phase === "running" && (
                                <p className="text-sm text-muted-foreground">Scanning...</p>
                            )}
                            {entries.map((entry, i) => (
                                <LogEntryRow key={i} entry={entry} />
                            ))}
                        </div>
                    )}

                    {phase === "done" && summary && (
                        <p className="text-sm font-medium text-center">
                            Imported {summary.imported} · Skipped {summary.skipped} · Failed {summary.failed}
                        </p>
                    )}

                    {phase === "done" && !summary && (
                        <p className="text-sm text-red-600">Import failed. Check server logs.</p>
                    )}

                    <div className="flex justify-end">
                        {phase === "idle" && (
                            <Button onClick={handleStart} disabled={!directory.trim()}>
                                Start Import
                            </Button>
                        )}
                        {phase === "running" && (
                            <Button disabled>Running...</Button>
                        )}
                        {phase === "done" && (
                            <Button onClick={handleClose}>Close</Button>
                        )}
                    </div>
                </div>
            </DialogContent>
        </Dialog>
    )
}
