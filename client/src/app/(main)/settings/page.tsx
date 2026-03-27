"use client"

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useState } from "react";
import { toast } from "sonner";
import { Loader2 } from "lucide-react";

export default function SettingsPage() {
	const [apiKey, setApiKey] = useState("");
	const [isSaving, setIsSaving] = useState(false);

	const handleSave = async (e: React.FormEvent) => {
		e.preventDefault();
		setIsSaving(true);
		try {
			const res = await fetch("/api/settings/llm", {
				method: "POST",
				headers: { "Content-Type": "application/json" },
				body: JSON.stringify({ api_key: apiKey }),
			});
			if (res.ok) {
				toast.success("Settings saved.");
			} else {
				toast.error("Failed to save settings.");
			}
		} catch {
			toast.error("Failed to save settings.");
		} finally {
			setIsSaving(false);
		}
	};

	return (
		<div className="max-w-2xl p-6 space-y-6">
			<h1 className="text-2xl font-bold">Settings</h1>
			<div className="space-y-1">
				<h2 className="text-lg font-medium">LLM Configuration</h2>
				<p className="text-sm text-muted-foreground">Configure your AI provider API key. Stored locally in ~/.openpaper/config.json.</p>
			</div>
			<form onSubmit={handleSave} className="space-y-4">
				<div className="space-y-2">
					<Label htmlFor="apiKey">API Key</Label>
					<Input
						id="apiKey"
						type="password"
						value={apiKey}
						onChange={(e) => setApiKey(e.target.value)}
						placeholder="sk-..."
						disabled={isSaving}
					/>
				</div>
				<Button type="submit" disabled={isSaving || !apiKey.trim()}>
					{isSaving ? <Loader2 className="h-4 w-4 animate-spin mr-2" /> : null}
					Save
				</Button>
			</form>
		</div>
	);
}
