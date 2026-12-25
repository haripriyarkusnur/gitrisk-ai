import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Decoration } from "../components/Graph3D";
import { Logo } from "../components/icons";
import { Notice } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { api } from "../services/api";

export default function Login() {
  const client = useQueryClient();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [creating, setCreating] = useState(false);
  const open = useApi<{ signup: boolean }>("/auth/options").data?.signup;
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError("");
    try {
      await api(creating ? "/auth/signup" : "/auth/login", "POST", form);
      await client.resetQueries();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  return (
    <main className="hero on-deep relative grid min-h-dvh !rounded-none !border-0 lg:grid-cols-[1.35fr_1fr]">
      <div className="relative flex min-h-[26rem] flex-col justify-between p-6 sm:p-10">
        <Decoration className="!absolute inset-x-0 top-10 bottom-28 sm:bottom-32 xl:bottom-48" />
        <div className="pointer-events-none relative"><Logo /></div>
        <p className="pointer-events-none relative max-w-xl text-3xl leading-tight font-semibold text-balance sm:text-4xl xl:text-5xl xl:leading-tight">See what a code change could break before you release it.</p>
      </div>
      <div className="relative flex items-start justify-center px-4 pb-10 sm:px-8 lg:items-center lg:py-10">
      <div className="card w-full max-w-md p-6 text-ink sm:p-9">
      <h1 className="mb-6 text-2xl font-semibold">{creating ? "Create your company" : "Sign in to your workspace"}</h1>
      <form key={String(creating)} onSubmit={submit} className="space-y-4">
        {error && <Notice tone="error">{error}</Notice>}
        {creating && <>
          <label className="block font-medium">Company name<input className="field mt-1.5 w-full font-normal" name="organization" autoComplete="organization" maxLength={200} required autoFocus /></label>
          <label className="block font-medium">Your name<input className="field mt-1.5 w-full font-normal" name="name" autoComplete="name" maxLength={200} required /></label>
        </>}
        <label className="block font-medium">Email<input className="field mt-1.5 w-full font-normal" name="email" type="email" autoComplete="username" required autoFocus={!creating} /></label>
        <label className="block font-medium">Password<input className="field mt-1.5 w-full font-normal" name="password" type="password" autoComplete={creating ? "new-password" : "current-password"} minLength={creating ? 12 : undefined} required />
          {creating && <span className="mt-1.5 block font-normal text-muted">At least 12 characters</span>}</label>
        <button className="button primary w-full" disabled={busy}>{creating ? "Create company" : "Sign in"}</button>
      </form>
      {open && (
        <p className="mt-6 border-t border-line pt-5 text-muted">
          {creating ? "Already have an account?" : "New here?"}{" "}
          <button type="button" className="cursor-pointer font-medium text-accent hover:underline" onClick={() => { setCreating(!creating); setError(""); }}>{creating ? "Sign in" : "Create a company"}</button>
        </p>
      )}
      </div>
      </div>
    </main>
  );
}
