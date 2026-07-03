import { Paperclip, Send, Loader2, AlertCircle, CheckCircle2 } from "lucide-react";
import { ChangeEvent, ClipboardEvent, FormEvent, useRef, useState } from "react";

type ChipLabel = "Job Description" | "Resume" | "Pasted Text" | "Uploaded Resume";

interface TextChip {
  id: string;
  kind: "text";
  content: string;
  preview: string;
  label: ChipLabel;
  charCount: number;
}

interface FileChip {
  id: string;
  kind: "file";
  filename: string;
  label?: "Uploaded Resume"; // unset while uploading; JD uploads morph into a TextChip instead
  status: "uploading" | "ready" | "error";
  errorMessage?: string;
}

type Chip = TextChip | FileChip;

export interface FileStageResult {
  ok: boolean;
  message?: string;
  kind?: "resume" | "jd";
  filename?: string;
  rawText?: string; // only present when kind === "jd"
}

interface InputBarProps {
  disabled: boolean;
  onSend: (message: string) => void;
  onFileStage: (file: File) => Promise<FileStageResult>;
}

export default function InputBar({ disabled, onSend, onFileStage }: InputBarProps) {
  const [value, setValue] = useState("");
  const [chips, setChips] = useState<Chip[]>([]);
  const fileInput = useRef<HTMLInputElement | null>(null);

  const PASTE_THRESHOLD = 300;
  const hasPendingUpload = chips.some((c) => c.kind === "file" && c.status === "uploading");

  function handlePaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const text = event.clipboardData.getData("text/plain");

    if (text.length > PASTE_THRESHOLD) {
      event.preventDefault(); // Stop it from going into the textarea

      // Re-pasting the same JD/resume text (e.g. retrying because nothing seemed to
      // happen) shouldn't stack up duplicate "[Label]" markers in the outgoing message.
      const isDuplicate = chips.some((c) => c.kind === "text" && c.content === text);
      if (isDuplicate) return;

      const chip: TextChip = {
        id: crypto.randomUUID(),
        kind: "text",
        content: text,
        preview: text.slice(0, 80) + (text.length > 80 ? "..." : ""),
        label: detectLabel(text),
        charCount: text.length,
      };

      setChips((prev) => [...prev, chip]);
    }
  }

  function detectLabel(text: string): "Job Description" | "Resume" | "Pasted Text" {
    const lower = text.toLowerCase();
    if (
      lower.includes("responsibilities") ||
      lower.includes("requirements") ||
      lower.includes("qualifications") ||
      lower.includes("job description") ||
      lower.includes("about the role")
    ) {
      return "Job Description";
    }
    if (
      lower.includes("education") &&
      lower.includes("experience") &&
      lower.includes("skills")
    ) {
      return "Resume";
    }
    return "Pasted Text";
  }

  function removeChip(id: string) {
    setChips((prev) => prev.filter((c) => c.id !== id));
  }

  function buildOutgoingMessage(): string {
    const chipContents = chips
      .map((chip) => {
        if (chip.kind === "text") return `[${chip.label}]\n${chip.content}`;
        if (chip.kind === "file" && chip.status === "ready" && chip.label) return `[${chip.label}: ${chip.filename}]`;
        return null;
      })
      .filter((entry): entry is string => Boolean(entry))
      .join("\n\n");

    return chipContents ? `${chipContents}\n\n${value}`.trim() : value.trim();
  }

  function doSend() {
    if (hasPendingUpload) return;
    const hasSendableChip = chips.some(
      (c) => c.kind === "text" || (c.kind === "file" && c.status === "ready")
    );
    if (!value.trim() && !hasSendableChip) return;

    onSend(buildOutgoingMessage());
    setValue("");
    setChips([]);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    doSend();
  }

  function handleFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;

    const id = crypto.randomUUID();
    const chip: FileChip = {
      id,
      kind: "file",
      filename: file.name,
      status: "uploading",
    };
    setChips((prev) => [...prev, chip]);

    onFileStage(file).then((result) => {
      setChips((prev) => {
        if (!result.ok) {
          return prev.map((c) =>
            c.id === id ? { ...c, status: "error", errorMessage: result.message } as FileChip : c
          );
        }
        if (result.kind === "jd" && result.rawText) {
          // A JD upload is indistinguishable from a paste once we have the extracted
          // text — morph it into the same TextChip used for pasted-JD content so it
          // flows through the exact same TAILOR_RESUME path with no special-casing.
          const jdChip: TextChip = {
            id,
            kind: "text",
            content: result.rawText,
            preview: result.rawText.slice(0, 80) + (result.rawText.length > 80 ? "..." : ""),
            label: "Job Description",
            charCount: result.rawText.length,
          };
          return prev.map((c) => (c.id === id ? jdChip : c));
        }
        return prev.map((c) =>
          c.id === id
            ? ({ ...c, status: "ready", label: "Uploaded Resume", filename: result.filename || (c as FileChip).filename } as FileChip)
            : c
        );
      });
    });
  }

  return (
    <form className="input-bar" onSubmit={submit}>
      {chips.length > 0 && (
        <div className="pasted-chips-list">
          {chips.map((chip) => (
            <div
              key={chip.id}
              className={`pasted-chip${chip.kind === "file" ? ` file-chip file-chip-${chip.status}` : ""}`}
            >
              <span className="chip-icon">
                {chip.kind === "text" && "📄"}
                {chip.kind === "file" && chip.status === "uploading" && <Loader2 size={14} className="spin" />}
                {chip.kind === "file" && chip.status === "ready" && <CheckCircle2 size={14} />}
                {chip.kind === "file" && chip.status === "error" && <AlertCircle size={14} />}
              </span>
              <div className="chip-body">
                {chip.kind === "text" ? (
                  <>
                    <span className="chip-label">{chip.label}</span>
                    <span className="chip-preview">{chip.preview}</span>
                  </>
                ) : (
                  <>
                    {chip.label && <span className="chip-label">{chip.label}</span>}
                    <span className="chip-preview">
                      {chip.filename}
                      {chip.status === "error" && chip.errorMessage ? ` — ${chip.errorMessage}` : ""}
                    </span>
                  </>
                )}
              </div>
              {chip.kind === "text" && <span className="chip-count">{chip.charCount} chars</span>}
              {chip.kind === "file" && (
                <span className="chip-count">
                  {chip.status === "uploading" ? "Uploading…" : chip.status === "ready" ? "Ready" : "Failed"}
                </span>
              )}
              <button
                type="button"
                className="chip-remove"
                onClick={() => removeChip(chip.id)}
                aria-label={`Remove ${chip.kind === "text" ? chip.label : chip.filename}`}
              >
                ✕
              </button>
            </div>
          ))}
        </div>
      )}

      <div className="input-row">
        <input ref={fileInput} type="file" accept=".pdf,.docx,.txt" hidden onChange={handleFile} />
        <button
          className="icon-button"
          type="button"
          disabled={disabled}
          onClick={() => fileInput.current?.click()}
          aria-label="Attach file"
          title="Only resumes and job descriptions can be uploaded"
        >
          <Paperclip size={20} />
        </button>
        <textarea
          value={value}
          disabled={disabled}
          rows={1}
          placeholder="Paste a JD, ask for a resume, or log an application"
          onChange={(event) => setValue(event.target.value)}
          onPaste={handlePaste}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              doSend();
            }
          }}
        />
        <button
          className="icon-button send-button"
          type="submit"
          disabled={disabled || hasPendingUpload || (!value.trim() && chips.length === 0)}
          aria-label="Send"
        >
          <Send size={20} />
        </button>
      </div>
    </form>
  );
}
