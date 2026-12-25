import { Link } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { Repository, Settings, User } from "../services/api";
import { AddPullRequest } from "./AddPullRequest";
import { Decoration } from "./Graph3D";
import { Hero } from "./ui";

/** What an organization sees before it has any data, with its own next step. */
export function GetStarted({ purpose }: { purpose: string }) {
  const user = useApi<User>("/me").data, settings = useApi<Settings>("/settings").data, repositories = useApi<Repository[]>("/repositories").data;
  if (!user || !settings || !repositories) return null;
  const connected = repositories.filter((r) => r.active);
  return (
    <Hero className="grid items-center overflow-hidden !p-0 lg:grid-cols-2">
      <div className="p-6 sm:p-10">
        <h2 className="text-2xl font-semibold sm:text-3xl">Analyze your first project</h2>
        <p className="mt-3 max-w-prose text-base text-deep-muted">{purpose}</p>
        <div className="mt-6">
          <p className="mb-2 font-medium">Paste a GitHub project or pull request link</p>
          <AddPullRequest />
        </div>
        <div className="mt-7 border-t border-white/15 pt-5">
          <h3 className="mb-2 font-medium">Get reports automatically</h3>
          {connected.length > 0 ? <p>Open a pull request in {connected.slice(0, 3).map((r) => r.full_name).join(", ")}{connected.length > 3 && ` or ${connected.length - 3} more`}. Its report appears here by itself.</p>
            : user.role !== "admin" ? <p>Ask an admin of {user.organization} to connect GitHub.</p>
              : settings.github_configured ? <a className="button inline-block" href="/api/github/install">Connect GitHub</a>
                : <><p className="mb-4 text-deep-muted">For private projects too. Link this server to GitHub first.</p><Link className="button inline-block" to="/settings">Open settings</Link></>}
        </div>
      </div>
      <Decoration className="h-72 sm:h-96" color="#4f86ff" />
    </Hero>
  );
}
