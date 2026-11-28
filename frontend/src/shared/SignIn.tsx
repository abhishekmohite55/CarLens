import { useEffect, useRef, useState, type FormEvent } from "react";
import { loadGoogle, setGoogleHandler } from "../app/google";
import { api, type Me } from "./api";

// Step 12 (docs/platform/12-admin-accounts.md): the admin signs in like everyone else, email + password or Google.
// The 6-digit code is asked afterwards by the admin app (AdminGate), once per session.

const fieldBase =
  "mt-1.5 w-full rounded-lg border border-neutral-700 bg-neutral-800/60 px-3 py-2.5 text-sm text-neutral-100 outline-none placeholder:text-neutral-600 focus-visible:border-blue-500 focus-visible:ring-2 focus-visible:ring-blue-500/20";

/** The dark admin card every sign-in step uses. */
export function AdminCard({ title, text, children }: { title: string; text: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen bg-neutral-950 font-admin">
      <div className="flex flex-1 flex-col items-center justify-center px-6 py-14">
        <div className="mb-8 flex items-center gap-2">
          <span className="grid h-9 w-9 place-items-center rounded-[11px] bg-neutral-100 font-display text-sm font-semibold text-neutral-950">CL</span>
          <span className="font-display text-base font-medium text-neutral-100">CarLens admin</span>
        </div>
        <div className="w-full max-w-sm rounded-2xl border border-neutral-800 bg-neutral-900 p-7 shadow-[0_16px_48px_-16px_#000000cc]">
          <h1 className="mb-1 font-display text-xl font-semibold text-neutral-100">{title}</h1>
          <p className="mb-6 text-sm text-neutral-400">{text}</p>
          {children}
        </div>
      </div>
    </div>
  );
}

export function Problem({ text }: { text: string }) {
  return text ? <p role="alert" className="rounded-lg border border-red-900 bg-red-950/40 px-3 py-2.5 text-sm text-red-400">{text}</p> : null;
}

export function SubmitButton({ busy, disabled, label, busyLabel }: { busy: boolean; disabled?: boolean; label: string; busyLabel: string }) {
  return (
    <button type="submit" disabled={busy || disabled}
      className="mt-1 w-full rounded-lg bg-neutral-100 py-2.5 text-sm font-medium text-neutral-950 transition-colors hover:bg-white disabled:cursor-not-allowed disabled:opacity-40">
      {busy ? busyLabel : label}
    </button>
  );
}

/** Google's own button (same as the app's sign-in page); hidden when Google sign-in is not set up. */
function GoogleAdminButton({ onSignedIn, onError }: { onSignedIn: (me: Me) => void; onError: (text: string) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [off, setOff] = useState(false);
  useEffect(() => {
    let live = true;
    setGoogleHandler(async (credential) => {
      try {
        onSignedIn(await api<Me>("/api/auth/google", { method: "POST", body: { credential } }));
      } catch (e) {
        onError(e instanceof Error ? e.message : "Google sign-in failed. Try again.");
      }
    });
    loadGoogle().then((google) => {
      if (!live) return;
      if (!google || !box.current) return setOff(true);
      google.renderButton(box.current, { theme: "filled_black", size: "large", shape: "pill", text: "continue_with",
        width: Math.min(320, Math.round(box.current.clientWidth || 320)) });
    });
    return () => { live = false; };
  }, [onSignedIn, onError]);
  if (off) return null;
  return (
    <>
      <div className="my-5 flex items-center gap-3 text-xs text-neutral-600"><span className="h-px flex-1 bg-neutral-800" />or<span className="h-px flex-1 bg-neutral-800" /></div>
      <div ref={box} className="flex min-h-11 justify-center" />
    </>
  );
}

/** Email + password or Google. */
export function SignIn({ title, onSignedIn }: { title: string; onSignedIn: (me: Me) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      onSignedIn(await api<Me>("/api/auth/login", { method: "POST", body: { email, password } }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Sign-in failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminCard title="Sign in" text={title}>
      <form onSubmit={submit} className="space-y-4">
        <label className="block">
          <span className="mb-1.5 block text-xs font-medium text-neutral-400">Email</span>
          <input className={fieldBase} type="email" autoComplete="username" required placeholder="you@example.com"
            value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="block">
          <span className="mb-1.5 block text-xs font-medium text-neutral-400">Password</span>
          <input className={`${fieldBase} font-mono tracking-wide`} type="password" autoComplete="current-password" required
            placeholder="••••••••" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <Problem text={error} />
        <SubmitButton busy={busy} label="Continue" busyLabel="Checking…" />
      </form>
      <GoogleAdminButton onSignedIn={onSignedIn} onError={setError} />
    </AdminCard>
  );
}

/** Step 12: after sign-in, an admin account becomes an admin in this session: own password (when it has a welcome
 * password) → authenticator setup with a QR code (first time) → the 6-digit code. */
export function AdminGate({ me, onChanged, onSignOut }: { me: Me; onChanged: (me: Me) => void; onSignOut: () => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [code, setCode] = useState("");
  const [setup, setSetup] = useState<{ secret: string; uri: string; qr: string } | null>(null);
  const step = me.must_change_password ? "password" : !me.totp_set ? "setup" : "code";

  const asked = useRef(false); // one setup call only (React's dev double effect would make two keys)
  useEffect(() => {
    if (step !== "setup" || asked.current) return;
    asked.current = true;
    api<{ secret: string; uri: string; qr: string }>("/api/auth/totp/setup", { method: "POST" })
      .then(setSetup).catch((e) => setError(e instanceof Error ? e.message : "Could not start the setup."));
  }, [step]);

  async function send(path: string, body: unknown) {
    setError("");
    setBusy(true);
    try {
      onChanged(await api<Me>(path, { method: "POST", body }));
      setCode("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "That did not work. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const codeInput = (
    <input className={`${fieldBase} text-center font-mono text-xl tracking-[0.35em]`} inputMode="numeric" autoComplete="one-time-code"
      maxLength={6} placeholder="000000" autoFocus value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
  );
  const other = <button type="button" onClick={onSignOut} className="mt-4 w-full text-center text-xs text-neutral-600 hover:text-neutral-400">Use a different account ({me.email})</button>;

  if (step === "password")
    return (
      <AdminCard title="Choose your own password" text="You signed in with a welcome password. Pick your own (at least 10 characters).">
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (password === again) void send("/api/auth/password", { password }); else setError("The two passwords differ."); }}>
          <input className={`${fieldBase} font-mono`} type="password" autoComplete="new-password" placeholder="New password" value={password} onChange={(e) => setPassword(e.target.value)} />
          <input className={`${fieldBase} font-mono`} type="password" autoComplete="new-password" placeholder="Same password again" value={again} onChange={(e) => setAgain(e.target.value)} />
          <Problem text={error} />
          <SubmitButton busy={busy} disabled={password.length < 10} label="Save password" busyLabel="Saving…" />
        </form>
        {other}
      </AdminCard>
    );

  if (step === "setup")
    return (
      <AdminCard title="Set up your authenticator" text="Scan the code with Google Authenticator (or any authenticator app), then type the 6-digit code it shows.">
        {setup ? (
          <div className="mb-5 space-y-3 text-center">
            <img src={setup.qr} alt="QR code for your authenticator app" className="mx-auto h-48 w-48 rounded-lg bg-white p-2" />
            <p className="text-xs text-neutral-500">Can't scan? Add the key by hand (time based):</p>
            <p className="select-all break-all font-mono text-sm text-neutral-200">{setup.secret}</p>
            <a href={setup.uri} className="text-xs text-blue-400 underline">Open in the authenticator app (on this phone)</a>
          </div>
        ) : <p className="mb-5 text-sm text-neutral-500">Making your key…</p>}
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void send("/api/auth/totp/confirm", { code }); }}>
          {codeInput}
          <Problem text={error} />
          <SubmitButton busy={busy} disabled={code.length < 6 || !setup} label="Confirm" busyLabel="Checking…" />
        </form>
        {other}
      </AdminCard>
    );

  return (
    <AdminCard title="Two-step verification" text="Enter the 6-digit code from your authenticator app.">
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void send("/api/auth/admin/verify", { code }); }}>
        {codeInput}
        <Problem text={error} />
        <SubmitButton busy={busy} disabled={code.length < 6} label="Verify" busyLabel="Checking…" />
      </form>
      {other}
    </AdminCard>
  );
}
