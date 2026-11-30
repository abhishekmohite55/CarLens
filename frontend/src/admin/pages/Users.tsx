import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../shared/api";
import { useMe } from "../../shared/useMe";
import { MarketTag, useMarket, withMarket } from "../market";
import { Badge, Button, td, th, useLoad, when } from "../ui";

type User = {
  id: number; email: string; role: string; status: string; tokens: number; has_password: boolean; google: boolean;
  locked: boolean; runs: number; sessions: number; created_at: string; last_login_at: string | null;
  market: "in" | "us" | null; run_markets: string[]; // stage M0: admin's pin; markets of their runs
  root?: boolean; totp_set?: boolean; must_change_password?: boolean; // step 12
};
const FILTERS = ["", "approved", "rejected", "pending"] as const;

/** Stage M0: the admin's pin on a user (empty = by location). Saved at once, one audit row per change. */
function MarketPin({ user, onSet }: { user: User; onSet: (market: string | null) => void }) {
  if (user.role === "admin") return <span className="text-neutral-500">—</span>;
  return (
    <select value={user.market ?? ""} onChange={(e) => onSet(e.target.value || null)} aria-label={`Market for ${user.email}`}
      className="rounded bg-neutral-900 px-2 py-0.5 text-xs text-neutral-300 outline-none">
      <option value="">By location</option>
      <option value="in">India</option>
      <option value="us">US</option>
    </select>
  );
}

/** Row tags while every market is shown: the pin, else the markets of the user's runs. */
function UserTags({ user }: { user: User }) {
  const markets = user.market ? [user.market] : user.run_markets;
  return <>{markets.map((m) => <MarketTag key={m} market={m} />)}</>;
}

export function Users() {
  const [status, setStatus] = useState<(typeof FILTERS)[number]>("");
  const market = useMarket();
  const load = useCallback(() => api<{ users: User[] }>(withMarket(`/api/admin/users${status ? `?status=${status}` : ""}`, market)), [status, market]);
  const { data, error, act, reload } = useLoad(load);
  const [creating, setCreating] = useState(false); // step 12: the "Create admin" box
  const post = (path: string, body?: unknown) => api(path, { method: "POST", body });
  const setMarket = (user: User, value: string | null) =>
    act(() => api(`/api/admin/users/${user.id}/market`, { method: "PATCH", body: { market: value } }));

  function resetPassword(user: User) {
    const password = window.prompt(`New password for ${user.email} (at least 10 characters). They are signed out everywhere.`);
    if (password) act(() => post(`/api/admin/users/${user.id}/password`, { password }));
  }
  function setTokens(user: User) {
    const value = window.prompt(`Tokens for ${user.email}`, String(user.tokens));
    if (value !== null && value.trim() !== "") act(() => api(`/api/admin/users/${user.id}/tokens`, { method: "PATCH", body: { set: Number(value) } }));
  }
  // − / + change the number on screen at once; it is saved 1 s after the last click, as one change and one
  // audit row (owner, 12 Nov; no "saving…" text: it moved the buttons). Leaving the page saves what is still waiting.
  const [pending, setPending] = useState<Record<number, number>>({});
  const timers = useRef<Record<number, number>>({});
  const pendingRef = useRef(pending);
  pendingRef.current = pending;

  const saveTokens = useCallback((userId: number) => {
    const value = pendingRef.current[userId];
    delete timers.current[userId];
    if (value === undefined) return;
    act(async () => {
      await api(`/api/admin/users/${userId}/tokens`, { method: "PATCH", body: { set: value } });
      setPending((p) => { const next = { ...p }; delete next[userId]; return next; });
    });
  }, [act]);

  function addTokens(user: User, add: number) {
    const current = pending[user.id] ?? user.tokens;
    setPending((p) => ({ ...p, [user.id]: Math.max(0, current + add) }));
    window.clearTimeout(timers.current[user.id]);
    timers.current[user.id] = window.setTimeout(() => saveTokens(user.id), 1000);
  }

  useEffect(() => {
    const flush = () => Object.keys(timers.current).forEach((id) => {
      window.clearTimeout(timers.current[Number(id)]);
      const value = pendingRef.current[Number(id)];
      // keepalive lets the request finish while the page closes
      if (value !== undefined) fetch(`/api/admin/users/${id}/tokens`, { method: "PATCH", keepalive: true,
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ set: value }) });
    });
    window.addEventListener("pagehide", flush);
    return () => { window.removeEventListener("pagehide", flush); flush(); };
  }, []);
  function remove(user: User) {
    if (window.confirm(`Delete ${user.email}? This cannot be undone.`)) act(() => api(`/api/admin/users/${user.id}`, { method: "DELETE" }));
  }

  // --- Step 12: admin accounts, root admin only (docs/platform/12-admin-accounts.md) ---
  const { me } = useMe();
  const isRoot = !!me?.root;
  function makeAdmin(user: User) {
    if (window.confirm(`Make ${user.email} an admin? They set up an authenticator at their next /admin visit.`))
      act(() => post(`/api/admin/users/${user.id}/make-admin`));
  }
  function changeEmail(user: User) {
    const email = window.prompt(`New email for ${user.email}`, user.email);
    if (!email || email === user.email) return;
    if (window.prompt("Type the new email again") !== email) return window.alert("The two emails differ. Nothing changed.");
    act(() => api(`/api/admin/users/${user.id}/email`, { method: "PATCH", body: { email } }));
  }
  function adminActions(u: User) {
    return (
      <>
        <Button onClick={() => changeEmail(u)}>Change email</Button>
        <Button onClick={() => resetPassword(u)}>Set password</Button>
        <Button onClick={() => { if (window.confirm(`Reset the authenticator of ${u.email}? They set up a new one at their next /admin visit.`)) act(() => post(`/api/admin/users/${u.id}/reset-authenticator`)); }}>Reset authenticator</Button>
        <Button onClick={() => { if (window.confirm(`Remove admin rights from ${u.email}?`)) act(() => post(`/api/admin/users/${u.id}/remove-admin`)); }}>Remove admin</Button>
        {u.sessions > 0 && <Button onClick={() => act(() => post(`/api/admin/users/${u.id}/signout`))}>Sign out</Button>}
        {u.runs === 0 && <Button kind="danger" onClick={() => remove(u)}>Delete</Button>}
      </>
    );
  }
  const adminNote = (u: User) => u.role === "admin" && (
    <span className="ml-1.5 text-xs text-neutral-500">{u.root ? "root" : !u.totp_set ? "2FA not set" : ""}{u.must_change_password ? " · welcome password" : ""}</span>
  );

  return (
    <div>
      <div className="mb-6 flex items-baseline justify-between">
        <h1 className="font-display text-xl sm:text-3xl font-light tracking-tight text-ink">Users & requests</h1>
        <select value={status} onChange={(e) => setStatus(e.target.value as typeof status)}
          className="rounded bg-neutral-900 px-3 py-1 text-sm text-neutral-300 outline-none">
          {FILTERS.map((f) => <option key={f || "all"} value={f}>{f || "all"}</option>)}
        </select>
      </div>
      {error && <p className="mb-3 text-sm text-red-400">{error}</p>}
      {/* Mobile cards */}
      <div className="sm:hidden space-y-2">
        {data?.users.map((u) => (
          <div key={u.id} className="rounded-2xl bg-card px-4 py-3 shadow-card">
            <div className="flex items-start justify-between gap-2">
              <span className="min-w-0 truncate text-sm text-neutral-200">
                {u.email}<UserTags user={u} />{adminNote(u)}{u.locked && <span className="ml-1.5 text-xs text-amber-400">locked</span>}
              </span>
              <Badge text={u.role === "admin" ? "admin" : u.status} />
            </div>
            <div className="mt-0.5 text-xs text-neutral-500">
              {u.runs} run{u.runs !== 1 ? "s" : ""} · last {when(u.last_login_at)}
            </div>
            {u.role !== "admin" && isRoot && ( // step 13: the market pin is the root admin's only
              <div className="mt-2 flex items-center gap-2 text-xs text-neutral-500">
                market <MarketPin user={u} onSet={(m) => setMarket(u, m)} />
              </div>
            )}
            {u.role !== "admin" && (
              <div className="mt-2 flex items-center gap-1">
                <span className="text-xs text-neutral-500">tokens</span>
                <Button onClick={() => addTokens(u, -1)} disabled={(pending[u.id] ?? u.tokens) === 0}>−</Button>
                <button onClick={() => setTokens(u)} className="w-8 text-center text-sm hover:underline">{pending[u.id] ?? u.tokens}</button>
                <Button onClick={() => addTokens(u, 1)}>+</Button>
              </div>
            )}
            {u.role !== "admin" && (
              <div className="mt-2 flex flex-wrap gap-1">
                {u.status !== "approved" && <Button kind="primary" onClick={() => act(() => post(`/api/admin/users/${u.id}/approve`))}>Approve</Button>}
                {u.status !== "rejected" && <Button onClick={() => act(() => post(`/api/admin/users/${u.id}/reject`))}>Reject</Button>}
                <Button onClick={() => resetPassword(u)}>Reset password</Button>
                {u.sessions > 0 && <Button onClick={() => act(() => post(`/api/admin/users/${u.id}/signout`))}>Sign out</Button>}
                {u.runs === 0 && <Button kind="danger" onClick={() => remove(u)}>Delete</Button>}
                {isRoot && <Button onClick={() => makeAdmin(u)}>Make admin</Button>}
              </div>
            )}
            {u.role === "admin" && isRoot && !u.root && <div className="mt-2 flex flex-wrap gap-1">{adminActions(u)}</div>}
          </div>
        ))}
        {data?.users.length === 0 && <p className="mt-4 text-sm text-neutral-500">Nobody here.</p>}
      </div>
      {/* Desktop table */}
      <div className="hidden sm:block">
        <table className="w-full">
          <thead>
            <tr>{["Email", "Sign-in", "Status", ...(isRoot ? ["Market"] : []), "Tokens", "Runs", "Last sign-in", ""].map((h) => <th key={h} className={th}>{h}</th>)}</tr>
          </thead>
          <tbody>
            {data?.users.map((u) => (
              <tr key={u.id}>
                <td className={td}>{u.email}<UserTags user={u} />{adminNote(u)}{u.locked && <span className="ml-2 text-xs text-amber-400">locked</span>}</td>
                <td className={td}>{[u.google && "Google", u.has_password && "password"].filter(Boolean).join(" + ")}</td>
                <td className={td}><Badge text={u.role === "admin" ? "admin" : u.status} /></td>
                {isRoot && <td className={td}><MarketPin user={u} onSet={(m) => setMarket(u, m)} /></td>}
                <td className={td}>
                  {u.role === "admin" ? "—" : (
                    <span className="flex items-center gap-1">
                      <Button onClick={() => addTokens(u, -1)} disabled={(pending[u.id] ?? u.tokens) === 0}>−</Button>
                      <button onClick={() => setTokens(u)} className="w-8 text-center hover:underline">{pending[u.id] ?? u.tokens}</button>
                      <Button onClick={() => addTokens(u, 1)}>+</Button>
                    </span>
                  )}
                </td>
                <td className={td}>{u.runs}</td>
                <td className={td}>{when(u.last_login_at)}</td>
                <td className={td}>
                  {u.role !== "admin" && (
                    <span className="flex flex-wrap gap-1">
                      {u.status !== "approved" && <Button kind="primary" onClick={() => act(() => post(`/api/admin/users/${u.id}/approve`))}>Approve</Button>}
                      {u.status !== "rejected" && <Button onClick={() => act(() => post(`/api/admin/users/${u.id}/reject`))}>Reject</Button>}
                      <Button onClick={() => resetPassword(u)}>Reset password</Button>
                      {u.sessions > 0 && <Button onClick={() => act(() => post(`/api/admin/users/${u.id}/signout`))}>Sign out</Button>}
                      {u.runs === 0 && <Button kind="danger" onClick={() => remove(u)}>Delete</Button>}
                      {isRoot && <Button onClick={() => makeAdmin(u)}>Make admin</Button>}
                    </span>
                  )}
                  {u.role === "admin" && isRoot && !u.root && <span className="flex flex-wrap gap-1">{adminActions(u)}</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {data?.users.length === 0 && <p className="mt-4 text-sm text-neutral-500">Nobody here.</p>}
      </div>
      {/* Owner 30 Nov: quiet pill fixed at the bottom-right of the screen; the usual way is "Make admin" on a user who signed up themselves. */}
      {isRoot && (
        <>
          <div className="h-16" aria-hidden="true" />{/* room so the button never covers the last row */}
          <button onClick={() => setCreating(true)} title="Create an admin with a welcome password"
            className="fixed right-4 bottom-4 z-20 rounded-full border border-neutral-700/60 bg-neutral-900/70 px-4 py-2 text-xs text-neutral-400 shadow-card backdrop-blur-sm transition-colors hover:bg-neutral-800 hover:text-neutral-200 sm:right-6 sm:bottom-6">
            + Create admin
          </button>
          {creating && <CreateAdminBox onClose={() => setCreating(false)} onCreated={() => { setCreating(false); void reload(); }} />}
        </>
      )}
    </div>
  );
}


/** Step 12 (owner 30 Nov): the root's "Create admin" box — email twice + welcome password; errors stay in the box. */
function CreateAdminBox({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const [email, setEmail] = useState("");
  const [again, setAgain] = useState("");
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const same = email.trim().toLowerCase() === again.trim().toLowerCase();
  const ready = email.includes("@") && same && password.length >= 10;
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!ready) return;
    setBusy(true);
    setProblem("");
    try {
      await api("/api/admin/admins", { method: "POST", body: { email: email.trim(), password } });
      onCreated();
    } catch (err) {
      setProblem(err instanceof Error ? err.message : "Could not create the admin.");
    } finally {
      setBusy(false);
    }
  }
  const field = "mt-1.5 w-full rounded-lg border border-neutral-700 bg-neutral-800/60 px-3 py-2.5 text-sm text-neutral-100 outline-none placeholder:text-neutral-600 focus-visible:border-blue-500";

  return (
    <div className="fixed inset-0 z-40 flex items-end justify-center bg-black/60 p-4 backdrop-blur-sm sm:items-center" onClick={onClose}>
      <form onSubmit={submit} onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-labelledby="create-admin-title"
        className="w-full max-w-sm rounded-2xl border border-neutral-800 bg-neutral-900 p-6 shadow-[0_16px_48px_-16px_#000000cc]">
        <h2 id="create-admin-title" className="font-display text-lg font-semibold text-neutral-100">Create admin</h2>
        <p className="mt-1 text-sm text-neutral-400">
          They sign in with this email and the welcome password, then choose their own password and set up the authenticator.
          Easier: let them sign up themselves and use <b>Make admin</b> on their row.
        </p>
        <label className="mt-5 block text-xs font-medium text-neutral-400">Email
          <input className={field} type="email" autoFocus autoComplete="off" placeholder="name@gmail.com" value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="mt-3 block text-xs font-medium text-neutral-400">Email again
          <input className={field} type="email" autoComplete="off" placeholder="name@gmail.com" value={again} onChange={(e) => setAgain(e.target.value)} />
          {again && !same && <span className="mt-1 block text-xs text-amber-400">The two emails differ.</span>}
        </label>
        <label className="mt-3 block text-xs font-medium text-neutral-400">Welcome password (at least 10 characters)
          <input className={`${field} font-mono`} type="text" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        {problem && <p role="alert" className="mt-4 rounded-lg border border-red-900 bg-red-950/40 px-3 py-2.5 text-sm text-red-400">{problem}</p>}
        <div className="mt-6 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-full px-4 py-2 text-sm text-neutral-400 hover:text-neutral-200">Cancel</button>
          <button type="submit" disabled={!ready || busy}
            className="rounded-full bg-neutral-100 px-5 py-2 text-sm font-medium text-neutral-950 hover:bg-white disabled:cursor-not-allowed disabled:opacity-40">
            {busy ? "Creating…" : "Create admin"}
          </button>
        </div>
      </form>
    </div>
  );
}
