import { MoreVertical } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { ApiError, chatStreamUrl, getHistory, promptInjectionReply, uploadResume } from "../../services/api";
import type { ChatMessage } from "../../types";
import InputBar, { type FileStageResult } from "./InputBar";
import MessageBubble from "./MessageBubble";
import { getLoadingMessage } from "./loadingMessages";
import pulsingBallLight from "../../logo/ball-animation.mp4";
import pulsingBallDark from "../../logo/ball-animation-dark.mp4";
import logoText from "../../logo/LOGO-text.png";

interface ChatWindowProps {
  token: string;
  activeSessionId: string | null;
  activeSessionTitle?: string;
  messages: ChatMessage[];
  onMessagesChange: (messages: ChatMessage[]) => void;
  onSessionCreated: (sessionId: string) => void;
  onSessionTitleUpdated: (sessionId: string, title: string) => void;
  onRenameSession?: (sessionId: string, title: string) => Promise<void>;
}

export default function ChatWindow({
  token,
  activeSessionId,
  activeSessionTitle,
  messages,
  onMessagesChange,
  onSessionCreated,
  onSessionTitleUpdated,
  onRenameSession,
}: ChatWindowProps) {
  const [isStreaming, setIsStreaming] = useState(false);
  const [activeTool, setActiveTool] = useState<string | null>(null);
  const streamIdRef = useRef(0);
  const messageEndRef = useRef<HTMLDivElement>(null);

  const [isDarkMode, setIsDarkMode] = useState(() => {
    return document.documentElement.getAttribute("data-theme") === "dark";
  });

  useEffect(() => {
    const observer = new MutationObserver((mutations) => {
      mutations.forEach((mutation) => {
        if (mutation.attributeName === "data-theme") {
          setIsDarkMode(document.documentElement.getAttribute("data-theme") === "dark");
        }
      });
    });
    observer.observe(document.documentElement, { attributes: true });
    return () => observer.disconnect();
  }, []);

  const hasMessages = messages.length > 0;
  const assistantDraftId = useMemo(() => `assistant-${Date.now()}`, [isStreaming]);

  useEffect(() => {
    messageEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const [showMenu, setShowMenu] = useState(false);
  const [chatCopied, setChatCopied] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  // Close the dropdown when clicking outside
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setShowMenu(false);
      }
    }
    
    if (showMenu) {
      document.addEventListener("mousedown", handleClickOutside);
    }
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
    };
  }, [showMenu]);

  const handleCopyChat = () => {
    const formattedChat = messages
      .map((msg) => {
        const prefix = msg.role === "assistant" ? "ai" : "human";
        let contentText = msg.content;
        
        let p = (msg.payload || {}) as any;
        if (typeof p === "string") {
          try { p = JSON.parse(p) as any; } catch { p = {}; }
        }
        
        if (msg.message_type === "email_card") {
          contentText = `To: ${p.to || ""}\nSubject: ${p.subject || ""}\n\n${p.body || ""}`;
        } else if (msg.message_type === "download_card") {
          contentText = `Download link: ${p.label || "Export"} (${(p.file_type || "").toUpperCase()})`;
        } else if (msg.message_type === "app_table") {
          const apps = (p.applications || []) as any[];
          contentText = apps
            .map(
              (app) =>
                `- ${app.company} | ${app.role} | Status: ${app.status} | Date: ${app.date_applied}`
            )
            .join("\n");
        }
        
        return `${prefix}: ${contentText}`;
      })
      .join("\n\n");

    navigator.clipboard.writeText(formattedChat);
    setChatCopied(true);
    setTimeout(() => {
      setChatCopied(false);
      setShowMenu(false);
    }, 2000);
  };

  async function sendMessage(text: string) {
    const trimmed = text.trim();
    if (!trimmed || isStreaming) return;

    const userMessage: ChatMessage = {
      id: crypto.randomUUID(),
      role: "user",
      content: trimmed,
      message_type: "text",
    };
    const assistantMessage: ChatMessage = {
      id: assistantDraftId,
      role: "assistant",
      content: "",
      message_type: "text",
    };
    onMessagesChange([...messages, userMessage]);
    setIsStreaming(true);

    const response = await fetch(chatStreamUrl(), {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ message: trimmed, session_id: activeSessionId }),
    });

    if (response.status === 401) {
      const { triggerUnauthorized } = await import("../../services/api");
      triggerUnauthorized();
      setIsStreaming(false);
      onMessagesChange([
        ...messages,
        userMessage,
        { ...assistantMessage, content: "Session expired. Please log in again." },
      ]);
      return;
    }

    if (!response.ok || !response.body) {
      setIsStreaming(false);
      const { responseError } = await import("../../services/api");
      const error = await responseError(response);
      onMessagesChange([...messages, userMessage, { ...assistantMessage, content: error.message || "Something went wrong." }]);
      return;
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let assistantText = "";
    const streamId = streamIdRef.current + 1;
    streamIdRef.current = streamId;
    let currentSessionId = activeSessionId;

    while (true) {
      const { value, done } = await reader.read();
      if (done || streamIdRef.current !== streamId) break;
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split("\n\n");
      buffer = events.pop() || "";

      for (const rawEvent of events) {
        const line = rawEvent.split("\n").find((entry) => entry.startsWith("data: "));
        if (!line) continue;
        const event = JSON.parse(line.slice(6)) as { type: string; content?: string; session_id?: string; title?: string; tool?: string };
        if (event.type === "session" && event.session_id) {
          currentSessionId = event.session_id;
          if (!activeSessionId) {
            onSessionCreated(event.session_id);
          }
        }
        if (event.type === "session_title_updated" && event.session_id && event.title) {
          onSessionTitleUpdated(event.session_id, event.title);
        }
        if (event.type === "tool_start" && event.tool) {
          setActiveTool(event.tool);
        }
        if (event.type === "tool_end") {
          setActiveTool(null);
        }
        if (event.type === "token" && event.content) {
          setActiveTool(null);
          assistantText += event.content;
          onMessagesChange([...messages, userMessage, { ...assistantMessage, content: assistantText }]);
        }
        if (event.type === "done") {
          setIsStreaming(false);
          setActiveTool(null);
        }
      }
    }
    setIsStreaming(false);
    setActiveTool(null);

    // Refresh history from backend to load rich cards/tables immediately
    if (currentSessionId) {
      try {
        const history = await getHistory(token, currentSessionId);
        onMessagesChange(history);
      } catch (err) {
        console.error("Failed to fetch message history:", err);
      }
    }
  }

  // Uploads silently in the background the moment a file is picked (chip shows
  // "Uploading..." in the input bar). No chat message is injected here — the
  // upload is only surfaced to the conversation once the user presses Send.
  // A resume upload flattens to a bare marker (the LLM gives a contextual
  // acknowledgment, see generic_chat.py). A JD upload flattens to the FULL
  // extracted text using the same "[Job Description]\n<text>" format as a
  // pasted-JD chip, so it flows through the exact same TAILOR_RESUME path
  // with no separate backend storage or lookup needed.
  async function stageFile(file: File): Promise<FileStageResult> {
    try {
      const result = await uploadResume(token, file, activeSessionId);
      if (!activeSessionId && result.sessionId) {
        onSessionCreated(result.sessionId);
      }
      return { ok: true, kind: result.kind, filename: result.filename, rawText: result.rawText };
    } catch (error) {
      const isInjection = error instanceof ApiError && error.code === "PROMPT_INJECTION_DETECTED";
      const message = isInjection
        ? promptInjectionReply()
        : error instanceof Error ? error.message : "Failed to upload file.";
      return { ok: false, message };
    }
  }

  return (
    <main className="chat-shell">
      <header className="chat-header">
        <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
          <img src={logoText} alt="fitmyCV core" className="logo-invert" style={{ height: "30px", objectFit: "contain" }} />
        </div>

        <div className="header-menu-container" ref={menuRef}>
          <button
            className="icon-button header-menu-btn"
            onClick={() => setShowMenu(!showMenu)}
            aria-label="More options"
            aria-expanded={showMenu}
          >
            <MoreVertical size={20} />
          </button>

          {showMenu && (
            <div className="header-dropdown">
              <button className="dropdown-item" onClick={handleCopyChat} type="button">
                {chatCopied ? "✓ Copied!" : "Copy chat history"}
              </button>
            </div>
          )}
        </div>
      </header>

      <section className={`message-list ${hasMessages ? "" : "is-empty"}`} aria-live="polite">
        {!hasMessages ? (
          <div className="empty-state">
            <h2>What are we applying to today?</h2>
            <p>Upload your base resume, paste a job description, or ask for an application update.</p>
          </div>
        ) : (
          messages.map((message) => <MessageBubble key={message.id} message={message} token={token} />)
        )}
        <div className="streaming-indicator-slot">
          {(isStreaming || activeTool) && (
            <>
              <video 
                key={isDarkMode ? "dark" : "light"}
                src={isDarkMode ? pulsingBallDark : pulsingBallLight} 
                className="streaming-video" 
                autoPlay 
                loop 
                muted 
                playsInline 
              />
              {activeTool && (
                <span className="tool-message">{getLoadingMessage(activeTool)}</span>
              )}
            </>
          )}
        </div>
        <div ref={messageEndRef} />
      </section>

      <InputBar onSend={sendMessage} onFileStage={stageFile} disabled={isStreaming} />
    </main>
  );
}
