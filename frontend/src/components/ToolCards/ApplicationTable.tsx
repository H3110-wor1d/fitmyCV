import type { ApplicationRow } from "../../types";

interface ApplicationTableProps {
  applications: ApplicationRow[];
}

export default function ApplicationTable({ applications }: ApplicationTableProps) {
  return (
    <div className="table-wrap">
      <table className="application-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>Company</th>
            <th>Role</th>
            <th>Status</th>
            <th>Email</th>
          </tr>
        </thead>
        <tbody>
          {applications.map((app) => (
            <tr key={app.id}>
              <td>{app.date_applied}</td>
              <td>{app.company}</td>
              <td>{app.role}</td>
              <td>
                <span className={`status-badge ${app.status.toLowerCase()}`}>{app.status}</span>
              </td>
              <td>{app.email || "-"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
