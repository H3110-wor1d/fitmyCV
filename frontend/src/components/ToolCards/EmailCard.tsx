import { useEffect, useRef, useState } from "react";
import { Copy, Check, Mail } from "lucide-react";
import gmailIcon from "../../logo/gmail-icon.png";

interface EmailCardProps {
  to: string;
  subject: string;
  body: string;
  mailto?: string;
}

export default function EmailCard({ to, subject, body }: EmailCardProps) {
  const [editableTo, setEditableTo] = useState<string>(to || "");
  const [editableSubject, setEditableSubject] = useState<string>(subject || "");
  const [editableBody, setEditableBody] = useState<string>(body || "");
  const [copied, setCopied] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = "auto";
    textarea.style.height = `${textarea.scrollHeight}px`;
  }, [editableBody]);

  const handleGmailOpen = () => {
    const url = `https://mail.google.com/mail/?view=cm&to=${encodeURIComponent(editableTo)}&su=${encodeURIComponent(editableSubject)}&body=${encodeURIComponent(editableBody)}`;
    window.open(url, "_blank");
  };

  const handleCopy = () => {
    const fullText = `To: ${editableTo}\nSubject: ${editableSubject}\n\n${editableBody}`;
    navigator.clipboard.writeText(fullText);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const wordCount = editableBody.trim().split(/\s+/).filter(Boolean).length;

  return (
    <div className="email-card">
      <div className="email-card-header">
        <Mail size={16} className="email-card-icon" />
        <div className="email-card-title">Application email draft</div>
      </div>
      <div className="email-card-meta">
        <div className="email-meta-row">
          <span className="email-meta-label">To:</span>
          <input
            type="text"
            className="email-meta-value email-meta-input"
            value={editableTo}
            onChange={(event) => setEditableTo(event.target.value)}
            placeholder="Recipient email address"
            style={{ width: "100%", background: "transparent", border: "none", outline: "none", color: "inherit", padding: 0 }}
          />
        </div>
        <div className="email-meta-row">
          <span className="email-meta-label">Subject:</span>
          <input
            type="text"
            className="email-meta-value email-meta-input"
            value={editableSubject}
            onChange={(event) => setEditableSubject(event.target.value)}
            placeholder="Email subject"
            style={{ width: "100%", background: "transparent", border: "none", outline: "none", color: "inherit", padding: 0 }}
          />
        </div>
      </div>
      <div className="email-card-body">
        <textarea
          ref={textareaRef}
          className="email-body-textarea"
          value={editableBody}
          onChange={(event) => setEditableBody(event.target.value)}
          style={{ overflowY: "hidden", resize: "none" }}
        />
        <div className="email-word-count">{wordCount} words</div>
      </div>
      <div className="email-card-actions">
        <button
          className="email-btn-copy"
          onClick={handleCopy}
          type="button"
          title={copied ? "Copied!" : "Copy email content"}
        >
          {copied ? <Check size={16} /> : <Copy size={16} />}
        </button>
        <button 
          className="email-btn-gmail" 
          onClick={handleGmailOpen} 
          type="button"
          title="Open in Gmail"
        >
          <img src={gmailIcon} alt="Gmail" style={{ width: "16px", height: "16px", flexShrink: 0 }} />
          <span style={{ fontWeight: 600 }}>Send via Gmail</span>
        </button>
      </div>
    </div>
  );
}
