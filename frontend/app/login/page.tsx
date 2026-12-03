"use client";

import { useState, type FormEvent } from "react";
import { Eye, EyeOff, Lock, Zap } from "lucide-react";
import { explain } from "@/lib/api";

export default function LoginPage() {
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [server, setServer] = useState(process.env.NEXT_PUBLIC_MT5_SERVER ?? "MetaQuotes-Demo");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [viewer, setViewer] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        // Copy/paste often adds invisible spaces around the password.
        body: JSON.stringify(viewer
          ? { viewer: true, password: password.trim() }
          : { login: Number(login), password: password.trim(), server: server.trim() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setError(explain(data.detail));
        return;
      }
      window.location.replace("/");
    } catch {
      setError("Could not reach the dashboard server.");
    } finally {
      setBusy(false);
      setPassword("");
    }
  }

  const input =
    "mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100";

  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center text-center">
          <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
            <Zap size={22} />
          </span>
          <h1 className="mt-3 text-xl font-semibold text-slate-900">BYTEFX Trader</h1>
          <p className="text-sm text-slate-500">{viewer ? "View-only access" : "Sign in with your MetaTrader 5 account"}</p>
        </div>
        <div className="mb-3 grid grid-cols-2 gap-1 rounded-lg bg-slate-100 p-1 text-sm font-medium">
          {[{ v: false, label: "MT5 account" }, { v: true, label: "View only" }].map((t) => (
            <button key={t.label} type="button" onClick={() => { setViewer(t.v); setError(null); }}
              className={`rounded-md px-3 py-1.5 ${viewer === t.v ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"}`}>
              {t.label}
            </button>
          ))}
        </div>
        <form onSubmit={submit} className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          {!viewer && (<>
          <label className="block text-xs font-medium text-slate-700" htmlFor="login">MT5 login</label>
          <input id="login" inputMode="numeric" autoComplete="username" required value={login}
            onChange={(e) => setLogin(e.target.value.replace(/\D/g, ""))} className={`num ${input}`} placeholder="115042927" />
          </>)}
          <label className={`${viewer ? "" : "mt-4 "}block text-xs font-medium text-slate-700`} htmlFor="password">Password</label>
          <div className="relative">
            <input id="password" type={show ? "text" : "password"} autoComplete="current-password" required value={password}
              onChange={(e) => setPassword(e.target.value)} className={`${input} pr-10`} />
            <button type="button" onClick={() => setShow(!show)} aria-label={show ? "Hide password" : "Show password"}
              className="absolute right-2 top-1/2 mt-0.5 -translate-y-1/2 rounded p-1 text-slate-500 hover:text-slate-800">
              {show ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
          {!viewer && (<>
          <label className="mt-4 block text-xs font-medium text-slate-700" htmlFor="server">Server</label>
          <input id="server" required value={server} onChange={(e) => setServer(e.target.value)} className={input} />
          </>)}
          {error && <p className="mt-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}
          <button type="submit" disabled={busy}
            className="mt-5 w-full rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:bg-indigo-300">
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
        <div className="mt-4 space-y-1.5 text-xs text-slate-500">
          <p className="flex items-center gap-1.5"><Lock size={13} /> {viewer ? "Use the view-only password you were given. You can see everything but not change anything." : "Use the MT5 account's master password."}</p>
          <p>Your password is checked by the bot on the trading PC and is never stored here.</p>
        </div>
      </div>
    </main>
  );
}
