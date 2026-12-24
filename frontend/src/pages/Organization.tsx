import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Empty, Loading, Notice, Page, Panel, Tag, when } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { api, type AuditEvent, type Repository, type User } from "../services/api";

const ROLES: Record<string, string> = { admin: "Admin", tech_lead: "Tech lead", developer: "Developer", qa: "QA engineer", devops: "DevOps engineer" };

export default function Organization({ user }: { user: User }) {
  const admin = user.role === "admin";
  const repositories = useApi<Repository[]>("/repositories");
  const users = useApi<User[]>(admin ? "/users" : null);
  const audit = useApi<AuditEvent[]>(admin ? "/audit" : null);
  return (
    <Page title={user.organization}>
      <Panel title="Repositories" note={admin ? "Critical paths raise the risk of changes that reach them. Without any, common names such as payment and auth are used." : undefined}>
        {!repositories.data ? <Loading error={repositories.error} /> : repositories.data.length === 0 ? <p className="text-muted">No repository is connected. An admin can connect GitHub in Settings.</p>
          : <ul className="divide-y divide-line">{repositories.data.map((r) => <RepositoryRow key={r.id} repository={r} users={users.data ?? []} admin={admin} />)}</ul>}
      </Panel>
      {admin && users.data && (
        <Panel title="People">
          <table className="table mb-4"><tbody>{users.data.map((u) => <tr key={u.id}><td>{u.name}</td><td>{u.email}</td><td>{ROLES[u.role]}</td></tr>)}</tbody></table>
          <AddUser />
        </Panel>
      )}
      {admin && audit.data && (
        <Panel title="Audit log" flush>
          {audit.data.length === 0 ? <Empty>No activity yet.</Empty> : (
            <div className="max-h-80 overflow-y-auto"><table className="table"><tbody>
              {audit.data.map((e) => <tr key={e.id}><td className="whitespace-nowrap">{when(e.created_at)}</td><td>{e.actor}</td><td>{e.action}</td><td className="text-muted"><code>{JSON.stringify(e.detail)}</code></td></tr>)}
            </tbody></table></div>
          )}
        </Panel>
      )}
    </Page>
  );
}

function RepositoryRow({ repository: r, users, admin }: { repository: Repository; users: User[]; admin: boolean }) {
  const client = useQueryClient();
  const [paths, setPaths] = useState(Object.entries(r.critical_paths).map(([k, v]) => `${k} ${v}`).join("\n"));
  const save = useMutation({
    mutationFn: (body: Partial<Repository>) => api(`/repositories/${r.id}`, "PATCH", body),
    onSuccess: () => client.invalidateQueries({ queryKey: ["/repositories"] }),
  });
  function savePaths() {
    const lines = paths.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => l.split(/\s+/));
    save.mutate({ critical_paths: Object.fromEntries(lines.map(([glob, weight]) => [glob, weight === undefined ? 1 : Number(weight)])) });
  }
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-2"><span className="font-medium">{r.full_name}</span>{r.is_demo && <Tag>Simulated</Tag>}{!r.active && <Tag>Not connected</Tag>}{r.restricted && <Tag>Restricted</Tag>}</div>
      {admin && (
        <details className="mt-1">
          <summary className="cursor-pointer text-muted">Configure</summary>
          <div className="mt-3 space-y-3">
            <label className="flex gap-2"><input type="checkbox" checked={r.post_comment} onChange={(e) => save.mutate({ post_comment: e.target.checked })} />Post a summary comment on each pull request</label>
            <label className="flex gap-2"><input type="checkbox" checked={r.restricted} onChange={(e) => save.mutate({ restricted: e.target.checked })} />Restrict access to admins and selected people</label>
            {r.restricted && users.filter((u) => u.role !== "admin").map((u) => (
              <label key={u.id} className="ml-6 flex gap-2"><input type="checkbox" checked={r.granted_user_ids.includes(u.id)} onChange={(e) => save.mutate({ granted_user_ids: e.target.checked ? [...r.granted_user_ids, u.id] : r.granted_user_ids.filter((x) => x !== u.id) })} />{u.name}</label>
            ))}
            <label className="block">Critical paths, one per line: a pattern, then a weight from 0 to 1
              <textarea className="field mt-1 block w-full max-w-md font-mono" rows={3} placeholder="services/payment* 1" value={paths} onChange={(e) => setPaths(e.target.value)} />
            </label>
            <button className="button" disabled={save.isPending} onClick={savePaths}>Save critical paths</button>
            <CoverageToken repository={r} />
            {save.error && <Notice tone="error">{save.error.message}</Notice>}
          </div>
        </details>
      )}
    </li>
  );
}

function CoverageToken({ repository }: { repository: Repository }) {
  const create = useMutation({ mutationFn: () => api<{ token: string }>(`/repositories/${repository.id}/coverage-token`, "POST") });
  return (
    <div>
      <p>Test coverage: let CI upload an LCOV report for each commit.</p>
      <button className="button mt-1" disabled={create.isPending} onClick={() => create.mutate()}>Create upload token</button>
      <p className="mt-1 text-muted">A new token replaces the previous one.</p>
      {create.data && (
        <div className="mt-2">
          <p>Store this token as a CI secret. It is shown only once.</p>
          <p className="mt-1"><code>{create.data.token}</code></p>
          <pre className="mt-2 overflow-x-auto rounded border border-line bg-page p-2 text-xs">{`curl --fail -H "Authorization: Bearer $GITRISK_COVERAGE_TOKEN" \\\n  --data-binary @lcov.info "${location.origin}/api/coverage?commit=<commit sha>"`}</pre>
        </div>
      )}
      {create.error && <Notice tone="error">{create.error.message}</Notice>}
    </div>
  );
}

function AddUser() {
  const client = useQueryClient();
  const add = useMutation({ mutationFn: (body: object) => api("/users", "POST", body), onSuccess: () => client.invalidateQueries({ queryKey: ["/users"] }) });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    add.mutate(Object.fromEntries(new FormData(form)), { onSuccess: () => form.reset() });
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
      <label>Name<input className="field mt-1 block" name="name" required /></label>
      <label>Email<input className="field mt-1 block" name="email" type="email" required /></label>
      <label>Role<select className="field mt-1 block" name="role" defaultValue="developer">{Object.entries(ROLES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      <label>Initial password<input className="field mt-1 block" name="password" type="password" minLength={12} autoComplete="new-password" required /></label>
      <button className="button" disabled={add.isPending}>Add person</button>
      {add.error && <Notice tone="error">{add.error.message}</Notice>}
    </form>
  );
}
