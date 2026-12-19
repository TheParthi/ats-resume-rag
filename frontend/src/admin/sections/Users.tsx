import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { IconSearch } from "../../components/icons";
import { ago, date } from "../../auth/format";
import { useLoad, type UserRow } from "../api";
import { Empty, LoadError, Loading, PageNav, SectionHead, Seg, Status, n } from "../ui";

const PER = 25;

export default function Users() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const status = params.get("status") ?? "";
  const page = Math.max(1, Number(params.get("page") ?? 1) || 1);
  const [typed, setTyped] = useState(q);

  // Search as you type, a moment after typing stops.
  useEffect(() => {
    if (typed === q) return;
    const t = window.setTimeout(() => {
      const next = new URLSearchParams(params);
      if (typed.trim()) next.set("q", typed.trim());
      else next.delete("q");
      next.delete("page");
      setParams(next, { replace: true });
    }, 300);
    return () => window.clearTimeout(t);
  }, [typed, q, params, setParams]);

  const path = `/admin/users?${new URLSearchParams({ q, status, page: String(page), per: String(PER) })}`;
  const { data, error, loading, reload } = useLoad<{ total: number; users: UserRow[] }>(path);

  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k !== "page") next.delete("page");
    setParams(next);
  };

  return (
    <>
      <SectionHead title="Users" sub="Every account, newest first. Open one to see its sessions, plan, payments and usage, and to act on it." />
      <div className="ad-toolbar">
        <div className="ad-search">
          <IconSearch />
          <label htmlFor="ad-user-q" className="ad-sr">
            Search users
          </label>
          <input
            id="ad-user-q"
            type="search"
            placeholder="Name, email or account number"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
          />
        </div>
        <Seg
          label="Account status"
          value={status}
          onChange={(v) => set("status", v)}
          options={[
            { value: "", label: "All" },
            { value: "active", label: "Active" },
            { value: "suspended", label: "Suspended" },
            { value: "deleted", label: "Deleted" },
          ]}
        />
      </div>

      {error && !data ? (
        <LoadError error={error} onRetry={reload} />
      ) : !data ? (
        <Loading />
      ) : data.users.length === 0 ? (
        <Empty>{q || status ? "No accounts match this search." : "No accounts yet. They appear here after the first Google sign-in."}</Empty>
      ) : (
        <>
          <div className="ad-table-wrap" aria-busy={loading}>
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Account</th>
                  <th scope="col">Status</th>
                  <th scope="col">Plan</th>
                  <th scope="col" className="num">Uses, 30 days</th>
                  <th scope="col">Joined</th>
                  <th scope="col">Last seen</th>
                </tr>
              </thead>
              <tbody>
                {data.users.map((u) => (
                  <tr key={u.id}>
                    <td>
                      <Link className="ad-rowlink" to={`/admin/users/${u.id}`}>
                        {u.name || u.email || `Account ${u.id}`}
                      </Link>
                      <span className="ad-cellsub">
                        {u.email ?? "email removed"}, #{u.id}
                      </span>
                    </td>
                    <td>
                      <Status value={u.status} />
                    </td>
                    <td className="nowrap">{u.plan ?? <span className="muted">Free</span>}</td>
                    <td className="num">{n(u.uses_30d)}</td>
                    <td className="nowrap">{date(u.created_at)}</td>
                    <td className="nowrap">{ago(u.last_seen_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <PageNav page={page} per={PER} total={data.total} onPage={(p) => set("page", String(p))} label="Users pages" />
        </>
      )}
    </>
  );
}
