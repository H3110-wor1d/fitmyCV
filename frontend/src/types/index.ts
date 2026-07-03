export type ChatRole = "user" | "assistant" | "system" | "tool";

export interface ChatMessage {
  id: string;
  role: ChatRole;
  content: string;
  message_type?: string;
  payload?: Record<string, unknown>;
}

export interface SessionSummary {
  id: string;
  title: string;
  created_at: string;
  last_active: string;
}

export interface DownloadFile {
  file_id: string;
  file_type: "docx" | "pdf" | "xlsx";
  label: string;
}

// Either a single file directly (excel exports, cover letters) or a `files`
// array offering a format choice (tailored resumes: DOCX + PDF).
export interface DownloadPayload extends Partial<DownloadFile> {
  files?: DownloadFile[];
}

export interface EmailPayload {
  to: string;
  subject: string;
  body?: string;
  gmail_url?: string;
}

export interface ApplicationRow {
  id: string;
  date_applied: string;
  company: string;
  role: string;
  email?: string;
  status: "Applied" | "Screening" | "Interview" | "Offer" | "Rejected" | "Withdrawn";
  notes?: string;
}
