import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, api } from "../services/api";
import { PrivateGuide } from "./ConnectGuide";
import { Notice } from "./ui";

/** Paste the address of a GitHub project or pull request to get a report. */
export function AddPullRequest() {
  const navigate = useNavigate(), client = useQueryClient();
  const add = useMutation({
    mutationFn: (url: string) => api<{ pull_request_id: number }>("/pull-requests", "POST", { url }),
    onSuccess: ({ pull_request_id }) => { void client.invalidateQueries(); navigate(`/pull-requests/${pull_request_id}`); },
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    add.mutate(String(new FormData(event.currentTarget).get("url")));
  }
  return (
    <div className="space-y-3">
      <form onSubmit={submit} className="flex flex-wrap gap-2">
        <input className="field min-w-0 flex-1 basis-64" name="url" aria-label="GitHub link" placeholder="https://github.com/owner/project" autoComplete="off" required />
        <button className="button primary" disabled={add.isPending}>{add.isPending ? "Reading GitHub…" : "Analyze"}</button>
      </form>
      {add.error && <Notice tone="error">{add.error.message}</Notice>}
      {add.error instanceof ApiError && add.error.status === 404 && <PrivateGuide />}
    </div>
  );
}
