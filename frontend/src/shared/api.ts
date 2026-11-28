// One way to call the backend from both apps. The session cookie is sent automatically (same address).
// Errors come back as {"error": {"code", "message"}} (older routes: {"detail": {"error": ...}}).

export class ApiError extends Error {
  /** problems: the fields a refused config / prompt save names. */
  constructor(public status: number, public code: string, message: string, public problems?: { field: string; message: string }[]) {
    super(message);
  }
}

export async function api<T>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  const response = await fetch(path, {
    method: options.method ?? "GET",
    headers: options.body === undefined ? undefined : { "Content-Type": "application/json" },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = data.error ?? data.detail?.error ?? {};
    throw new ApiError(response.status, error.code ?? "error", error.message ?? `Request failed (${response.status}).`, error.problems);
  }
  return data as T;
}

export type Me = { email: string; role: "admin" | "user"; status: "pending" | "approved" | "rejected"; tokens: number;
  // Step 12 (docs/platform/12-admin-accounts.md): only for admin accounts. role is "admin" only after the 6-digit code
  // in this session (admin_verified); before that the account acts as a normal user.
  admin_account?: boolean; admin_verified?: boolean; totp_set?: boolean; must_change_password?: boolean; root?: boolean };
