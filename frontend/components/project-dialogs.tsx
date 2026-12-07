"use client";

import { Loader2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";

export function RenameDialog({
  projectId,
  currentTitle,
  open,
  onOpenChange,
  onRenamed,
}: {
  projectId: string;
  currentTitle: string;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onRenamed: (title: string) => void;
}) {
  const [title, setTitle] = useState(currentTitle);
  const [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    setBusy(true);
    try {
      const p = await api.renameResearch(projectId, title.trim());
      onRenamed(p.title);
      onOpenChange(false);
      toast.success("Project renamed");
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => { if (o) setTitle(currentTitle); onOpenChange(o); }}>
      <DialogContent>
        <form onSubmit={save}>
          <DialogHeader>
            <DialogTitle>Rename project</DialogTitle>
          </DialogHeader>
          <Input className="my-4" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} autoFocus />
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={busy || !title.trim()}>{busy && <Loader2 className="animate-spin" />} Save</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function DeleteDialog({
  projectId,
  title,
  open,
  onOpenChange,
  onDeleted,
}: {
  projectId: string;
  title: string;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onDeleted: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const del = async () => {
    setBusy(true);
    try {
      await api.deleteResearch(projectId);
      toast.success("Project deleted");
      onOpenChange(false);
      onDeleted();
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete this project?</DialogTitle>
          <DialogDescription>
            “{title}” and its report, evidence and activity log will be permanently deleted. Retrieved sources stay in the
            Knowledge Library. This cannot be undone.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="destructive" onClick={del} disabled={busy}>{busy && <Loader2 className="animate-spin" />} Delete</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
