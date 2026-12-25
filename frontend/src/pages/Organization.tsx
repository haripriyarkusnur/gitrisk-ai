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
        {!repositories.data ? <Loading error={repositories.error} /> : repositories.data.length === 0 ? <p className="text-muted">No repository yet. Paste a GitHub link on the Analyze page, or connect GitHub in Settings.</p>
          : <ul className="divide-y divide-line">{repositories.data.map((r) => <RepositoryRow key={r.id} repository={r} users={users.data ?? []} admin={admin} />)}</ul>}
      </Panel>
      {admin && users.data && (
        <Panel title="Members" note="Give a new member their email address and first password. They sign in with them on the same sign-in page.">
          <ul className="mb-5 divide-y divide-line border-t border-line">{users.data.map((u) => <Member key={u.id} member={u} self={u.id === user.id} />)}</ul>
          <AddUser />
        </Panel>
      )}
      {admin && audit.data && (
        <Panel title="Audit log" flush>
          {audit.data.length === 0 ? <Empty>No activity yet.</Empty> : (
            <div className="max-h-80 overflow-y-auto"><table className="table stack"><tbody>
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
      <div className="flex flex-wrap items-center gap-2"><span className="font-medium">{r.full_name}</span>{r.is_demo && <Tag>Simulated</Tag>}{r.is_public_link ? <Tag>Added by link</Tag> : !r.active && <Tag>Not connected</Tag>}{r.restricted && <Tag>Restricted</Tag>}</div>
      {admin && (
        <details className="mt-1">
          <summary className="cursor-pointer text-muted">Configure</summary>
          <div className="mt-3 space-y-3">
            {!r.is_public_link && <label className="flex gap-2"><input type="checkbox" checked={r.post_comment} onChange={(e) => save.mutate({ post_comment: e.target.checked })} />Post a summary comment on each pull request</label>}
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

function Member({ member: u, self }: { member: User; self: boolean }) {
  const client = useQueryClient();
  const [mode, setMode] = useState<"view" | "edit" | "delete">("view");
  const refresh = () => { setMode("view"); return client.invalidateQueries(); };
  const save = useMutation({ mutationFn: (body: object) => api(`/users/${u.id}`, "PATCH", body), onSuccess: refresh });
  const remove = useMutation({ mutationFn: () => api(`/users/${u.id}`, "DELETE"), onSuccess: refresh });
  const open = (next: typeof mode) => { save.reset(); remove.reset(); setMode(next); };
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const { password, ...body } = Object.fromEntries(new FormData(event.currentTarget));
    save.mutate(password ? { ...body, password } : body);
  }
  if (mode === "edit") return (
    <li className="py-4">
      <form onSubmit={submit} aria-label={`Edit ${u.name}`} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <label>Name<input className="field mt-1 block w-full" name="name" defaultValue={u.name} maxLength={200} required autoFocus /></label>
          <label>Email<input className="field mt-1 block w-full" name="email" type="email" defaultValue={u.email} required /></label>
          <label>Role<select className="field mt-1 block w-full" name="role" defaultValue={u.role}>{Object.entries(ROLES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <label>New password<input className="field mt-1 block w-full" name="password" type="password" minLength={12} autoComplete="new-password" placeholder="Leave empty to keep" /></label>
        </div>
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <div className="flex gap-2"><button className="button primary" disabled={save.isPending}>Save changes</button><button type="button" className="button" onClick={() => open("view")}>Cancel</button></div>
      </form>
    </li>
  );
  return (
    <li className="space-y-3 py-3">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <div className="min-w-0 flex-1 basis-56"><div className="font-medium break-words">{u.name} {self && <Tag>You</Tag>}</div><div className="break-words text-muted">{u.email}</div></div>
        <div className="w-32">{ROLES[u.role]}</div>
        <div className="flex gap-2 sm:w-40">
          <button className="button" aria-label={`Edit ${u.name}`} onClick={() => open("edit")}>Edit</button>
          {!self && <button className="button" aria-label={`Delete ${u.name}`} onClick={() => open("delete")}>Delete</button>}
        </div>
      </div>
      {mode === "delete" && (
        <div role="group" aria-label={`Delete ${u.name}?`} className="flex flex-wrap items-center gap-3 rounded-xl border border-line bg-soft px-4 py-3">
          <p className="flex-1 basis-60">Delete {u.name}? They are signed out and can no longer sign in. Reports they requested stay.</p>
          <button className="button !border-critical !text-critical" autoFocus disabled={remove.isPending} onClick={() => remove.mutate()}>Yes, delete</button>
          <button className="button" onClick={() => open("view")}>Cancel</button>
        </div>
      )}
      {remove.error && <Notice tone="error">{remove.error.message}</Notice>}
    </li>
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
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3 border-t border-line pt-5">
      <h3 className="w-full font-medium">Add a member</h3>
      <label className="w-full sm:w-auto">Name<input className="field mt-1 block w-full" name="name" required /></label>
      <label className="w-full sm:w-auto">Email<input className="field mt-1 block w-full" name="email" type="email" required /></label>
      <label className="w-full sm:w-auto">Role<select className="field mt-1 block w-full" name="role" defaultValue="developer">{Object.entries(ROLES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      <label className="w-full sm:w-auto">Initial password<input className="field mt-1 block w-full" name="password" type="password" minLength={12} autoComplete="new-password" required /></label>
      <button className="button" disabled={add.isPending}>Add member</button>
      {add.error && <Notice tone="error">{add.error.message}</Notice>}
    </form>
  );
}
