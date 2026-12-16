"use client";

import { useMutation } from "@tanstack/react-query";
import { MessageSquareWarning } from "lucide-react";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { ErrorText } from "@/components/ui/feedback";
import { Field, Select, Textarea } from "@/components/ui/input";
import { api } from "@/lib/api";

// "Report a problem / Suggestion" on every page (ENG-03): two clicks to send.
export function FeedbackButton() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState("problem");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const send = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.set("kind", kind);
      form.set("text", text);
      // Path and query only: the server stores nothing else about where the user was.
      form.set("page_url", `${window.location.pathname}${window.location.search}`);
      if (file) form.set("screenshot", file);
      return api("/feedback", { method: "POST", form });
    },
  });
  const close = () => {
    setOpen(false);
    setText("");
    setFile(null);
    setFileError(null);
    send.reset();
  };
  const pick = (f: File | null) => {
    setFileError(null);
    if (f && !["image/png", "image/jpeg"].includes(f.type)) {
      setFileError("Choose a PNG or JPEG image.");
      return;
    }
    if (f && f.size > 5 * 1024 * 1024) {
      setFileError("The image is larger than 5 MB.");
      return;
    }
    setFile(f);
  };

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="flex items-center gap-1.5 rounded-md px-2 py-1.5 text-sm text-muted-foreground hover:bg-muted"
      >
        <MessageSquareWarning className="size-4" />
        <span className="hidden lg:inline">Report a problem</span>
        <span className="sr-only lg:hidden">Report a problem or suggestion</span>
      </button>
      <Dialog open={open} onClose={close} title="Report a problem or suggestion">
        {send.isSuccess ? (
          <div className="grid gap-4">
            <p role="status">Thank you. The Admin has been told.</p>
            <div>
              <Button onClick={close}>Close</Button>
            </div>
          </div>
        ) : (
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              send.mutate();
            }}
          >
            <p className="text-sm text-muted-foreground">
              You are on <code>{pathname}</code>. This address is sent with your note.
            </p>
            <Field label="Type">
              <Select value={kind} onChange={(e) => setKind(e.target.value)}>
                <option value="problem">Problem: something is wrong</option>
                <option value="suggestion">Suggestion: it could be better</option>
              </Select>
            </Field>
            <Field label="What happened?" hint="Say what you did and what you expected.">
              <Textarea value={text} onChange={(e) => setText(e.target.value)} required minLength={3} maxLength={5000} rows={5} />
            </Field>
            <Field label="Screenshot (optional)" hint="PNG or JPEG, up to 5 MB. Check it shows nothing confidential.">
              <input
                type="file"
                accept="image/png,image/jpeg"
                onChange={(e) => pick(e.target.files?.[0] ?? null)}
                className="text-sm"
              />
            </Field>
            {fileError ? (
              <p role="alert" className="text-sm text-destructive">
                {fileError}
              </p>
            ) : null}
            <ErrorText error={send.error} />
            <div className="flex gap-2">
              <Button type="submit" disabled={send.isPending || text.trim().length < 3}>
                Send
              </Button>
              <Button type="button" variant="outline" onClick={close}>
                Cancel
              </Button>
            </div>
          </form>
        )}
      </Dialog>
    </>
  );
}
