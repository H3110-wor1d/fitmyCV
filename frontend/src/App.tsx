import { useEffect, useState } from "react";

import ChatWindow from "./components/Chat/ChatWindow";
import { getHistory } from "./services/api";
import type { ChatMessage } from "./types";

// This reference build has no login -- the backend resolves every request to
// a single fixed demo user (see backend/deps.py), so any token value works
// here. Swap this out along with backend/deps.py if you add real auth.
const DEMO_TOKEN = "demo";

export default function App() {
  const [activeSessionId, setActiveSessionId] = useState<string | null>(() =>
    localStorage.getItem("fitmycv_session_id")
  );
  const [messages, setMessages] = useState<ChatMessage[]>([]);

  useEffect(() => {
    const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.setAttribute("data-theme", prefersDark ? "dark" : "light");
  }, []);

  useEffect(() => {
    if (!activeSessionId) {
      setMessages([]);
      return;
    }
    getHistory(DEMO_TOKEN, activeSessionId)
      .then(setMessages)
      .catch(() => setMessages([]));
  }, [activeSessionId]);

  return (
    <div className="app-shell sidebar-collapsed">
      <ChatWindow
        token={DEMO_TOKEN}
        activeSessionId={activeSessionId}
        messages={messages}
        onMessagesChange={setMessages}
        onSessionCreated={(sessionId) => {
          setActiveSessionId(sessionId);
          localStorage.setItem("fitmycv_session_id", sessionId);
        }}
        onSessionTitleUpdated={() => {}}
      />
    </div>
  );
}
