import {
  clearTokens,
  getAccessToken,
  getRefreshToken,
  isAccessTokenExpiringSoon,
  storeTokens,
  getStoredPlayer,
  type StoredPlayer,
} from './tokens';
import { isAddressedGamePath } from './leagues';

if (import.meta.env.PROD && !import.meta.env.VITE_API_URL) {
  throw new Error('VITE_API_URL is required in production builds');
}
export const API_BASE = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';

/**
 * The slug the browser e2e seed and the first production seed use.
 *
 * Only a last-resort default now — for a `:slug` route param that is somehow
 * absent, and for `activeSlug` before the member's leagues have loaded. Batch 8
 * took it out of the pages and Batch 30 put the league in the URL, so nothing
 * reads it as "the league" any more.
 */
export const DEFAULT_LEAGUE_SLUG = 'the-coupon';

/**
 * The `detail` a login (or a session unlock) carries when the account has no credential
 * to check — an admin cleared it and the member has not chosen a new one yet (Batch 66).
 *
 * A code rather than a sentence because two screens route on it: `/login` and the stored
 * session's PIN gate both send the member to `/set-pin` instead of telling them their
 * PIN is wrong, which would send them round the forgot-PIN loop that got them here.
 */
export const PIN_NOT_SET = 'PIN_NOT_SET';

/**
 * An answer from the API that was not a success — the request reached the server and
 * came back refused.
 *
 * `message` is still the `detail` string, so every caller that reads `err.message`
 * predates this class and keeps working. What it adds is `status`, which is the only
 * thing that separates "the server refused you" from "we never heard back" — and on the
 * pick path those two are different enough that Batch 90 exists to tell them apart.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly data: Record<string, unknown> | null;
  readonly code: string | undefined;

  constructor(status: number, detail: string, data: Record<string, unknown> | null = null) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.data = data;
    this.code = typeof data?.code === "string" ? data.code : undefined;
  }
}

/**
 * The request did not produce an answer at all — offline, DNS, a dropped connection, or
 * a timeout we imposed ourselves.
 *
 * `mayHaveLanded` is the field that matters and the reason this class exists. A write
 * that never left the device can be retried freely; a write that left and went unanswered
 * **cannot**, because the server may have applied it. On the pick path a blind retry of
 * the second kind can overwrite a claim the member has since changed their mind about, so
 * this flag is what lets `usePickEditor` queue one and merely *check* the other.
 *
 * It is set from what we can actually know: a `fetch` we refused to start because the
 * browser reported itself offline definitely never landed. Anything else — including a
 * connection that dropped a millisecond later — might have.
 */
export class NetworkError extends Error {
  readonly mayHaveLanded: boolean;

  constructor(message: string, mayHaveLanded: boolean, options?: { cause?: unknown }) {
    super(message, options);
    this.name = 'NetworkError';
    this.mayHaveLanded = mayHaveLanded;
  }
}

/** Extra, non-`RequestInit` options `apiFetch` understands. */
export interface ApiFetchOptions extends RequestInit {
  /**
   * Abort the request after this many milliseconds and raise a `NetworkError` whose
   * `mayHaveLanded` is `true`.
   *
   * Opt-in, and deliberately not a default: a read that hangs is a spinner, while a
   * *write* that hangs leaves the member staring at a claim they cannot tell the state
   * of. Only the pick submission sets it today.
   */
  timeoutMs?: number;
  /** Bind deferred writes to their originating member, including refresh/retry. */
  expectedMemberId?: string;
  /**
   * A 401 whose `detail` is this is the answer to the request, not an expired session: raise
   * it as an `ApiError` instead of refreshing, asking again and then signing the member out.
   */
  answer401?: string;
}

let refreshPromise: Promise<void> | null = null;

class SessionRejected extends Error {
  constructor(message:string,readonly memberId:string|undefined,readonly accessToken:string|null,readonly refreshToken:string|null){super(message);}
}

async function expireSession(error:SessionRejected):Promise<never>{
  requireMember(error.memberId);
  if(getAccessToken()!==error.accessToken||getRefreshToken()!==error.refreshToken){
    throw new ApiError(409,'The signed-in session changed.',{code:'SESSION_CHANGED'});
  }
  await clearTokens();
  // Cache cleanup may await while another sign-in establishes a new session.
  if(getStoredPlayer()||getAccessToken()||getRefreshToken()){
    throw new ApiError(409,'The signed-in session changed.',{code:'SESSION_CHANGED'});
  }
  const {pathname,search,hash}=window.location;
  window.location.href=isAddressedGamePath(pathname)
    ? `/login?next=${encodeURIComponent(pathname+search+hash)}` : '/login';
  throw new Error('Session expired',{cause:error});
}

function requireMember(expected?: string): void {
  if (expected && getStoredPlayer()?.id !== expected) {
    throw new ApiError(409, 'The signed-in member changed. Choose again.', {code:'SESSION_CHANGED'});
  }
}

async function silentRefresh(): Promise<void> {
  const refreshToken = getRefreshToken();
  const player = getStoredPlayer();
  const accessToken=getAccessToken();
  if (!refreshToken || !player) throw new SessionRejected('No refresh token',player?.id,accessToken,refreshToken);
  const resp = await sendRequest(`${API_BASE}/api/v1/auth/refresh`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refresh_token: refreshToken }),
  });
  const data = await resp.json();
  // A late refresh must neither replace nor clear a different member's session.
  if (getRefreshToken() !== refreshToken || getStoredPlayer()?.id !== player.id) {
    throw new ApiError(409, 'The signed-in member changed. Choose again.', {code:'SESSION_CHANGED'});
  }
  if (!resp.ok) {
    if (resp.status === 401 || resp.status === 403) {
      throw new SessionRejected('Refresh failed',player.id,accessToken,refreshToken);
    }
    throw new ApiError(resp.status, 'Could not refresh this session');
  }
  storeTokens(data.access_token, data.refresh_token, player);
}

async function responseValue<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const fallback = `API error ${response.status}`;
    let detail: unknown;
    try { detail = (await response.json()).detail; } catch { detail = undefined; }
    const data = detail && typeof detail === 'object' && !Array.isArray(detail)
      ? detail as Record<string,unknown> : null;
    const message = typeof detail === 'string' ? detail
      : typeof data?.message === 'string' ? data.message
      : typeof data?.code === 'string' ? data.code : fallback;
    throw new ApiError(response.status, message, data);
  }
  if (response.status === 204) return undefined as T;
  try { return await response.json() as T; }
  catch (cause) {
    throw new NetworkError('The response ended before its receipt could be read.', true, {cause});
  }
}

/**
 * Spend the stored refresh token for a new pair, leaving storage untouched on failure.
 *
 * Batch 123. On a cold start with an expired access token the app demanded a PIN, even
 * though the thirty-day refresh token beside it was still perfectly good. That is
 * ordinarily a nuisance; it becomes a lockout when somebody else is spending the
 * account's five attempts, because display names are on every leaderboard and the lock
 * is account-wide. A member holding a valid session has already proved who they are and
 * should not be asked to prove it again through the one path an attacker can close.
 *
 * Distinct from `silentRefresh`, which clears the session when the refresh fails —
 * correct there, because that is a live session whose token has died. Here a dead token
 * means "fall back to the PIN screen", and that screen needs the stored player to
 * render, so nothing is thrown away.
 */
export async function refreshStoredSession(): Promise<StoredPlayer | null> {
  const refreshToken = getRefreshToken();
  const player = getStoredPlayer();
  const accessToken = getAccessToken();
  if (!refreshToken || !player) return null;
  try {
    const resp = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (!resp.ok) return null;
    const data = (await resp.json()) as { access_token: string; refresh_token: string };
    if (getRefreshToken() !== refreshToken || getAccessToken() !== accessToken || getStoredPlayer()?.id !== player.id) return null;
    storeTokens(data.access_token, data.refresh_token, player);
    return player;
  } catch {
    // Offline, or the API is unreachable. Not an authentication answer, so it must not
    // read as one — the PIN screen is the fallback either way.
    return null;
  }
}

async function ensureFreshToken(): Promise<void> {
  if (!isAccessTokenExpiringSoon()) return;
  if (!refreshPromise) {
    refreshPromise = silentRefresh().finally(() => {
      refreshPromise = null;
    });
  }
  await refreshPromise;
}

export async function apiFetch<T>(
  path: string,
  options: ApiFetchOptions = {},
): Promise<T> {
  const expectedMemberId = options.expectedMemberId ?? getStoredPlayer()?.id;
  requireMember(expectedMemberId);
  try { await ensureFreshToken(); }
  catch(error){ if(error instanceof SessionRejected)return expireSession(error);throw error; }
  requireMember(expectedMemberId);

  const accessToken = getAccessToken();
  const { timeoutMs, expectedMemberId: requestedMemberId, answer401, ...init } = options;
  void requestedMemberId;
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string>),
  };
  if (accessToken) headers['Authorization'] = `Bearer ${accessToken}`;

  const resp = await sendRequest(`${API_BASE}${path}`, { ...init, headers }, timeoutMs);

  requireMember(expectedMemberId);

  // 401 only, deliberately — do not add 403 here (Batch 61).
  //
  // The API moved to fastapi 0.141, where `HTTPBearer` answers a *missing* credential
  // with 401 instead of the 403 that fastapi 0.111 sent. That is the correct code:
  // RFC 7235 reserves 403 for a caller who is authenticated and still forbidden. So
  // this branch now also catches the anonymous case, which previously fell through to
  // the generic error below — a silent refresh followed by `/login` is a better answer
  // for a member whose access token has gone missing than an error toast.
  //
  // Widening this to `|| resp.status === 403` would be a regression, not a belt-and-
  // braces: a genuine 403 is a signed-in member hitting something they may not have,
  // and refreshing then redirecting would sign them out for asking.
  //
  // The redirect is safe because every bearer-protected call sits under
  // `<ProtectedRoute />`; the six public routes reach no such endpoint. And nothing
  // needed to change for the deploy gap — Vercel ships this app on merge while the API
  // waits for `/ship-prod`, so for a while the old 403 arrives and takes exactly the
  // path it takes today.
  if (resp.status === 401) {
    requireMember(expectedMemberId);
    if (answer401 !== undefined) {
      const body = await resp.json().catch(() => null);
      if (body?.detail === answer401) throw new ApiError(401, answer401);
    }
    try {
      if (!refreshPromise) refreshPromise = silentRefresh().finally(() => { refreshPromise = null; });
      await refreshPromise;
    } catch (error) {
      if (!(error instanceof SessionRejected)) throw error;
      return expireSession(error);
    }
    requireMember(expectedMemberId);
    const retryToken = getAccessToken();
    if (retryToken) headers['Authorization'] = `Bearer ${retryToken}`;
    const retryRefreshToken = getRefreshToken();
    const retry = await sendRequest(`${API_BASE}${path}`, { ...init, headers }, timeoutMs);
    requireMember(expectedMemberId);
    if (retry.status === 401) {
      if (getAccessToken() !== retryToken || getRefreshToken() !== retryRefreshToken) {
        throw new ApiError(409, 'This session changed while the request was in flight.', {code:'SESSION_CHANGED'});
      }
      return expireSession(new SessionRejected('Access token rejected',expectedMemberId,retryToken,retryRefreshToken));
    }
    const result = await responseValue<T>(retry);
    requireMember(expectedMemberId);
    return result;
  }
  const result = await responseValue<T>(resp);
  requireMember(expectedMemberId);
  return result;
}

/** The API's `detail` for a wrong current PIN on a change. */
const CURRENT_PIN_WRONG = 'Current PIN is incorrect';

/**
 * Change the signed-in member's PIN, for the site admin's longer one (Batch 303).
 *
 * The API answers a mistyped current PIN with a 401. Read as an expired session it would be
 * sent twice, spending two of the three tries an hour on one slip, and then sign them out.
 */
export function changePin(currentPin: string, newPin: string): Promise<void> {
  return apiFetch<void>('/api/v1/auth/me/pin', {
    method: 'PUT',
    body: JSON.stringify({ current_pin: currentPin, new_pin: newPin }),
    answer401: CURRENT_PIN_WRONG,
  });
}

/**
 * What the API says about the signed-in account's PIN, or null when it does not say.
 *
 * Asked in the background, so it never ends a session: a refusal here is left for the next
 * request the member actually makes, which `apiFetch` answers as it always has.
 */
export async function fetchPinRule(): Promise<{
  id: string;
  must_choose_longer_pin?: boolean;
} | null> {
  try {
    await ensureFreshToken();
    const resp = await sendRequest(`${API_BASE}/api/v1/auth/me`, {
      headers: { Authorization: `Bearer ${getAccessToken()}` },
    });
    return resp.ok ? await resp.json() : null;
  } catch {
    return null;
  }
}

/**
 * One `fetch`, with the two failure modes separated before they reach a caller.
 *
 * The browser gives every transport failure the same shape — a `TypeError` — whether the
 * request never left or left and went unanswered, and that distinction is exactly what a
 * write has to have. Two things narrow it: refusing to start while `navigator.onLine` is
 * false (which means it definitely did not land), and imposing our own deadline (which
 * means it did leave, so it might have).
 *
 * `navigator.onLine` is only ever trusted in the *negative*. `true` means "there is a
 * network interface", not "the server is reachable" — a captive portal or a pub's dead
 * wifi reports online — so it is used to prove a request never left and never to promise
 * one will arrive.
 */
async function sendRequest(
  url: string,
  init: RequestInit,
  timeoutMs?: number,
): Promise<Response> {
  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    throw new NetworkError('You are offline', false);
  }

  if (timeoutMs === undefined) {
    try {
      return await fetch(url, init);
    } catch (cause) {
      throw new NetworkError('The network request failed', true, { cause });
    }
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (cause) {
    throw new NetworkError('The network request failed', true, { cause });
  } finally {
    clearTimeout(timer);
  }
}
