import { useState } from "react";

import { getSignedFileUrl } from "../../services/api";
import type { DownloadFile, DownloadPayload } from "../../types";

interface DownloadCardProps {
  payload: DownloadPayload;
  token: string;
}

export default function DownloadCard({ payload, token }: DownloadCardProps) {
  // Multi-format case (tailored resumes: DOCX + PDF) vs. the original single-file
  // shape (excel exports, cover letters) -- both render through this one component.
  const files: DownloadFile[] = payload.files && payload.files.length > 0
    ? payload.files
    : payload.file_id
      ? [{ file_id: payload.file_id, file_type: payload.file_type!, label: payload.label || "Download" }]
      : [];

  const [selectedId, setSelectedId] = useState(files[0]?.file_id);
  const selected = files.find((f) => f.file_id === selectedId) ?? files[0];

  async function download() {
    if (!selected) return;
    const url = await getSignedFileUrl(token, selected.file_id);
    window.open(url, "_blank", "noopener,noreferrer");
  }

  if (!selected) return null;

  return (
    <div className="download-card">
      <div className="download-card-icon" aria-hidden="true">
        📄
      </div>
      <div className="download-card-info">
        <span className="download-card-name" title={payload.label || selected.label}>
          {payload.label || selected.label}
        </span>
        {files.length > 1 ? (
          <select
            className="download-card-format-select"
            value={selectedId}
            onChange={(e) => setSelectedId(e.target.value)}
            aria-label="Choose file format"
          >
            {files.map((f) => (
              <option key={f.file_id} value={f.file_id}>
                {f.file_type.toUpperCase()}
              </option>
            ))}
          </select>
        ) : (
          <span className="download-card-meta">{selected.file_type.toUpperCase()} · Ready to download</span>
        )}
      </div>
      <button className="download-card-btn" onClick={download}>
        ↓ Download
      </button>
    </div>
  );
}
