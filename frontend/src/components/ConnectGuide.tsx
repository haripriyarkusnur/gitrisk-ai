import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { useApi } from "../hooks/useApi";
import { api, type Settings, type User } from "../services/api";
import { Notice } from "./ui";

const local = ["localhost", "127.0.0.1"].includes(location.hostname);

const Steps = ({ children }: { children: ReactNode }) => <ol className="guide">{children}</ol>;
const Out = ({ to, children }: { to: string; children: ReactNode }) => <a href={to} target="_blank" rel="noreferrer">{children}</a>;

/** Shown when GitHub hides a pasted project: what to do, for this person on this server. */
export function PrivateGuide() {
  const user = useApi<User>("/me").data, settings = useApi<Settings>("/settings").data;
  if (!user || !settings) return null;
  const connected = settings.installations.length > 0;
  return (
    <section aria-label="How to open a private project" className="space-y-5 rounded-2xl border border-line bg-surface p-5 text-ink">
      <div>
        <h3 className="text-base font-semibold">We cannot open this project yet</h3>
        <p className="mt-1 max-w-prose text-muted">GitHub hides private projects, so there are two possible reasons.</p>
      </div>
      <div>
        <h4 className="font-medium">1. The link has a mistake</h4>
        <p className="mt-1 max-w-prose text-muted">Open your project on GitHub and copy the address from the top of the browser again.</p>
      </div>
      <div>
        <h4 className="font-medium">2. The project is private</h4>
        {!settings.github_configured ? (
          <><p className="mt-1 mb-3 max-w-prose text-muted">GitRisk AI needs your permission on GitHub to read private projects. This is set up once.</p><ServerSetup settings={settings} /></>
        ) : user.role !== "admin" ? (
          <p className="mt-1 max-w-prose text-muted">Ask an admin of {user.organization} to open Settings, choose Connect GitHub and allow this project. Then paste the link again.</p>
        ) : connected ? (
          <Steps>
            <li>Open <Out to="https://github.com/settings/installations">your installed apps on GitHub</Out>. For a project owned by a GitHub organization, open that organization's settings and choose GitHub Apps.</li>
            <li>Next to GitRisk AI, choose <b>Configure</b>.</li>
            <li>Under <b>Repository access</b>, choose <b>Only select repositories</b> and add this project.</li>
            <li>Choose <b>Save</b>, come back here and choose <b>Analyze</b> again.</li>
          </Steps>
        ) : (
          <Steps>
            <li><a className="button primary my-1 inline-block" href="/api/github/install">Connect GitHub</a></li>
            <li>GitHub asks where to install. Choose the account that owns the project.</li>
            <li>Choose <b>Only select repositories</b>, pick this project and choose <b>Install</b>.</li>
            <li>GitHub brings you back here. Paste the link again and choose <b>Analyze</b>.</li>
          </Steps>
        )}
      </div>
      <p className="max-w-prose border-t border-line pt-4 text-muted">Never share a GitHub password or token here. Parts of an analyzed project are sent to the services listed in Settings, so ask the owner first if the code is not yours.</p>
    </section>
  );
}

/** One-time link between this server and GitHub. Nothing needs a terminal or a settings file. */
export function ServerSetup({ settings }: { settings: Settings }) {
  const start = useMutation({
    mutationFn: () => api<{ action: string; manifest: string }>("/github/app/manifest", "POST"),
    onSuccess: ({ action, manifest }) => {
      // GitHub expects a form sent by the browser, and then shows its own page to confirm.
      const form = Object.assign(document.createElement("form"), { method: "post", action });
      form.append(Object.assign(document.createElement("input"), { type: "hidden", name: "manifest", value: manifest }));
      document.body.append(form);
      form.submit();
    },
  });
  if (!settings.github_app.can_manage)
    return <p className="max-w-prose">Ask the person who runs this server to open Settings and link it to GitHub.</p>;
  return (
    <div className="space-y-5">
      <Steps>
        <li><button type="button" className="button primary my-1" disabled={start.isPending || start.isSuccess} onClick={() => start.mutate()}>Set up with GitHub</button>
          <p className="text-muted">You go to GitHub. Every field is already filled in.</p></li>
        <li>On GitHub, choose <b>Create GitHub App</b>. You come back here, and the details are saved for you.</li>
        <li>Choose <b>Connect GitHub</b> and pick the projects to allow.</li>
      </Steps>
      {start.error && <Notice tone="error">{start.error.message}</Notice>}
      <p className="max-w-prose text-muted">It can read code, and write checks and comments on pull requests, only in the projects you pick. You can remove it on GitHub at any time.</p>
      <details className="rounded-xl border border-line px-4 py-3">
        <summary className="cursor-pointer font-medium">I already have a GitHub App</summary>
        <AppDetails settings={settings} />
      </details>
    </div>
  );
}

function AppDetails({ settings }: { settings: Settings }) {
  const client = useQueryClient();
  const save = useMutation({ mutationFn: (body: object) => api("/github/app", "PUT", body), onSuccess: () => client.invalidateQueries({ queryKey: ["/settings"] }) });
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const { key, ...body } = Object.fromEntries(new FormData(event.currentTarget));
    save.mutate({ ...body, private_key: await (key as File).text() });
  }
  const field = "field mt-1 block w-full";
  return (
    <div className="mt-4 space-y-5">
      <p className="max-w-prose text-muted">Open <Out to="https://github.com/settings/apps">your GitHub Apps</Out>, choose <b>Edit</b> next to yours, and copy the details from that page.</p>
      <form onSubmit={submit} aria-label="GitHub App details" className="max-w-2xl space-y-4">
        <label className="block font-medium">App ID<input className={field} name="app_id" inputMode="numeric" pattern="\s*[0-9]+\s*" autoComplete="off" required />
          <span className="mt-1 block font-normal text-muted">A number near the top, under About</span></label>
        <label className="block font-medium">Client secret<input className={field} name="client_secret" type="password" minLength={10} autoComplete="off" required />
          <span className="mt-1 block font-normal text-muted">Choose Generate a new client secret and copy it at once. GitHub shows it only one time</span></label>
        <label className="block font-medium">Private key<input className={field} name="key" type="file" accept=".pem" required />
          <span className="mt-1 block font-normal text-muted">At the bottom, choose Generate a private key. Then pick the .pem file that downloads</span></label>
        {!local && <label className="block font-medium">Webhook secret<input className={field} name="webhook_secret" type="password" autoComplete="off" />
          <span className="mt-1 block font-normal text-muted">The same text as in the app's Webhook section. Without it, automatic reports do not work</span></label>}
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <button className="button primary" disabled={save.isPending}>{save.isPending ? "Checking with GitHub…" : "Check and save"}</button>
        <p className="text-muted">The details are stored encrypted on this server and are never shown again.</p>
      </form>
      <div>
        <h5 className="font-medium">Your app must also have these settings</h5>
        <Rows rows={[
          ["Callback URL", <code>{location.origin}/api/github/callback</code>],
          ["Request user authorization (OAuth) during installation", "Ticked"],
          ["Webhook", local ? "Active is not ticked, because GitHub cannot reach this computer" : <code>{settings.github_app.webhook_url}</code>],
          ["Repository permissions", "Checks: Read and write. Contents: Read-only. Pull requests: Read and write"],
          ...(local ? [] : [["Subscribe to events", "Pull request"] as [string, string]]),
        ]} />
      </div>
    </div>
  );
}

/** For the server's owner, once GitHub is linked. */
export function SavedApp({ settings }: { settings: Settings }) {
  const client = useQueryClient(), [asking, setAsking] = useState(false);
  const remove = useMutation({ mutationFn: () => api("/github/app", "DELETE"), onSuccess: () => { setAsking(false); return client.invalidateQueries(); } });
  const { slug, source, can_manage } = settings.github_app;
  if (!can_manage || source !== "settings") return null;
  return (
    <div className="mt-5 border-t border-line pt-4">
      <div className="flex flex-wrap items-center gap-3"><span className="text-muted">Linked through your GitHub App <Out to={`https://github.com/apps/${slug}`}>{slug}</Out></span>
        {!asking && <button className="button" onClick={() => setAsking(true)}>Remove details</button>}</div>
      {asking && (
        <div role="group" aria-label="Remove the GitHub details?" className="mt-3 flex flex-wrap items-center gap-3 rounded-xl border border-line bg-soft px-4 py-3">
          <p className="flex-1 basis-60">Remove the saved details? Private projects and automatic reports stop for every company on this server. Existing reports stay.</p>
          <button className="button !border-critical !text-critical" disabled={remove.isPending} onClick={() => remove.mutate()}>Yes, remove</button>
          <button className="button" onClick={() => setAsking(false)}>Cancel</button>
        </div>
      )}
      {remove.error && <Notice tone="error">{remove.error.message}</Notice>}
    </div>
  );
}

const Rows = ({ rows }: { rows: [ReactNode, ReactNode][] }) => (
  <dl className="mt-3 divide-y divide-line rounded-xl border border-line">
    {rows.map(([k, v], i) => <div key={i} className="grid gap-x-5 gap-y-0.5 px-4 py-2.5 md:grid-cols-[15rem_minmax(0,1fr)]"><dt className="font-medium break-words">{k}</dt><dd className="min-w-0 break-words text-muted">{v}</dd></div>)}
  </dl>
);
