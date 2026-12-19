import { Link, useSearchParams } from "react-router-dom";
import { useLoad, type AuditEntry } from "../api";
import { Empty, LoadError, Loading, PageNav, SectionHead } from "../ui";
import { actionLabel, AuditDetails, auditWhen } from "./auditText";

const PER = 50;

function Target({ t }: { t: string | null | undefined }) {
  if (!t) return <span className="muted">—</span>;
  const [kind, id] = t.split(":");
  if (kind === "user" && id) return <Link className="ad-rowlink" to={`/admin/users/${id}`}>Account {id}</Link>;
  if (kind === "plan" && id) return <Link className="ad-rowlink" to={`/admin/plans/${id}`}>Plan {id}</Link>;
  if (kind === "payment") return <>Payment {id}</>;
  if (kind === "settings") return <>Settings: {id?.replace(/_/g, " ")}</>;
  return <>{t}</>;
}

export default function Audit() {
  const [params, setParams] = useSearchParams();
  const action = params.get("action") ?? "";
  const page = Math.max(1, Number(params.get("page") ?? 1) || 1);
  const { data, error, reload } = useLoad<{ total: number; actions: string[]; entries: AuditEntry[] }>(
    `/admin/audit?${new URLSearchParams({ action, page: String(page), per: String(PER) })}`,
  );
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k !== "page") next.delete("page");
    setParams(next);
  };

  return (
    <>
      <SectionHead title="Audit log" sub="Every admin change and security event, newest first. Entries can't be edited or deleted, not even from here." />
      <div className="ad-toolbar">
        <div style={{ minWidth: 240 }}>
          <label htmlFor="au-action" className="ad-sr">
            Filter by event
          </label>
          <select id="au-action" value={action} onChange={(e) => set("action", e.target.value)} disabled={!data}>
            <option value="">All events</option>
            {data?.actions.map((a) => (
              <option key={a} value={a}>
                {actionLabel(a)}
              </option>
            ))}
          </select>
        </div>
      </div>
      {error && !data ? (
        <LoadError error={error} onRetry={reload} />
      ) : !data ? (
        <Loading />
      ) : data.entries.length === 0 ? (
        <Empty>{action ? "No events of this kind." : "Nothing recorded yet."}</Empty>
      ) : (
        <>
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Event</th>
                  <th scope="col">By</th>
                  <th scope="col">About</th>
                  <th scope="col">Details</th>
                </tr>
              </thead>
              <tbody>
                {data.entries.map((e, i) => (
                  <tr key={e.id ?? i}>
                    <td className="nowrap">{auditWhen(e.at)}</td>
                    <td>{actionLabel(e.action)}</td>
                    <td>{e.actor_email ?? (e.actor_user_id ? `Account ${e.actor_user_id}` : <span className="muted">System</span>)}</td>
                    <td className="nowrap">
                      <Target t={e.target} />
                    </td>
                    <td style={{ minWidth: 260 }}>
                      <AuditDetails details={e.details} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <PageNav page={page} per={PER} total={data.total} onPage={(p) => set("page", String(p))} label="Audit pages" />
        </>
      )}
    </>
  );
}
