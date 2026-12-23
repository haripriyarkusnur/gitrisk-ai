import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Notice } from "../components/ui";
import { api } from "../services/api";

export default function Login() {
  const client = useQueryClient();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      await api("/auth/login", "POST", { email: form.get("email"), password: form.get("password") });
      await client.resetQueries();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  return (
    <main className="mx-auto max-w-sm px-4 pt-24">
      <h1 className="text-2xl font-semibold">GitRisk AI</h1>
      <p className="mt-1 mb-6 text-muted">See what a pull request could affect before you merge it.</p>
      <form onSubmit={submit} className="space-y-4">
        {error && <Notice tone="error">{error}</Notice>}
        <label className="block">Email<input className="field mt-1 w-full" name="email" type="email" autoComplete="username" required autoFocus /></label>
        <label className="block">Password<input className="field mt-1 w-full" name="password" type="password" autoComplete="current-password" required /></label>
        <button className="button primary w-full" disabled={busy}>Sign in</button>
      </form>
    </main>
  );
}
