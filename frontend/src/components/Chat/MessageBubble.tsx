import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Copy, Check } from "lucide-react";

import type { ApplicationRow, ChatMessage, DownloadPayload, EmailPayload } from "../../types";
import ApplicationTable from "../ToolCards/ApplicationTable";
import DownloadCard from "../ToolCards/DownloadCard";
import EmailCard from "../ToolCards/EmailCard";
import ballIcon from "../../logo/ball-icon.png";

interface MessageBubbleProps {
  message: ChatMessage;
  token: string;
}

export default function MessageBubble({ message, token }: MessageBubbleProps) {
  const [copied, setCopied] = useState(false);

  let payload = (message.payload || {}) as any;
  if (typeof payload === "string") {
    try {
      payload = JSON.parse(payload) as any;
    } catch (e) {
      console.error("Failed to parse message payload:", e);
      payload = {};
    }
  }

  const getCopyableText = () => {
    if (message.message_type === "email_card") {
      return `To: ${payload.to || ""}\nSubject: ${payload.subject || ""}\n\n${payload.body || ""}`;
    }
    if (message.message_type === "download_card") {
      const formats = payload.files?.length
        ? payload.files.map((f: { file_type: string }) => f.file_type.toUpperCase()).join("/")
        : (payload.file_type || "").toUpperCase();
      return `Download link: ${payload.label || "Export"} (${formats})`;
    }
    if (message.message_type === "app_table") {
      const apps = (payload.applications || []) as ApplicationRow[];
      return apps
        .map(
          (app) =>
            `- ${app.company} | ${app.role} | Status: ${app.status} | Date: ${app.date_applied}`
        )
        .join("\n");
    }
    return message.content;
  };

  const handleCopy = () => {
    navigator.clipboard.writeText(getCopyableText());
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const getFormattedTime = () => {
    const timeVal = (message as any).created_at || (message as any).timestamp;
    const date = timeVal ? new Date(timeVal) : new Date();
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  };

  const isAgent = message.role === "assistant" || message.role === "system";

  return (
    <div className={`message-wrapper ${isAgent ? "agent" : "user"}`}>
      
      {/* AI text — no bubble */}
      {isAgent && message.content && (
        <div className="message-agent-row">
          <img src={ballIcon} className="message-avatar" alt="Fitze Avatar" />
          <div className="message-bubble agent">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
          </div>
        </div>
      )}

      {/* User text — with bubble */}
      {!isAgent && (
        <div className="message-bubble user">
          {message.content}
        </div>
      )}

      {/* Tool cards render below text, inline in flow */}
      {message.message_type === "download_card" && (
        <DownloadCard payload={payload as unknown as DownloadPayload} token={token} />
      )}
      {message.message_type === "email_card" && (
        <EmailCard
          to={(payload.to || "") as string}
          subject={(payload.subject || "") as string}
          body={(payload.body || "") as string}
          mailto={(payload.mailto || "") as string}
        />
      )}
      {message.message_type === "app_table" && (
        <ApplicationTable applications={(payload.applications || []) as ApplicationRow[]} />
      )}

      {/* Hover actions */}
      <div className="message-actions">
        <span className="message-time">{getFormattedTime()}</span>
        <button 
          className="message-copy-btn" 
          onClick={handleCopy} 
          type="button"
          title={copied ? "Copied!" : "Copy text"}
          style={{ display: "inline-flex", alignItems: "center", justifyContent: "center" }}
        >
          {copied ? <Check size={13} /> : <Copy size={13} />}
        </button>
      </div>

    </div>
  );
}
