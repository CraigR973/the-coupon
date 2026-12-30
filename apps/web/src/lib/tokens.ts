import { forgetLeagueContext } from './leagueRecency';
import { forgetShortlists } from './shortlist';
import type { OddsFormat } from './types';

const KEYS = {
  access: 'coupon_access',
  refresh: 'coupon_refresh',
  player: 'coupon_player',
} as const;

export interface StoredPlayer {
  id: string;
  displayName: string;
  role: 'player' | 'admin';
  timezone: string;
  /** Absent on sessions stored before Batch 9 — callers default to decimal. */
  oddsFormat?: OddsFormat;
  avatarUrl?: string | null;
  /**
   * The API's word that this is the site admin's account and its PIN is still short (Batch
   * 303). Absent on a session stored before that, and for as long as the API does not say.
   */
  mustChooseLongerPin?: boolean;
}

export function storeTokens(access: string, refresh: string, player: StoredPlayer): void {
  localStorage.setItem(KEYS.access, access);
  localStorage.setItem(KEYS.refresh, refresh);
  localStorage.setItem(KEYS.player, JSON.stringify(player));
}

export function getAccessToken(): string | null {
  return localStorage.getItem(KEYS.access);
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(KEYS.refresh);
}

export function getStoredPlayer(): StoredPlayer | null {
  const raw = localStorage.getItem(KEYS.player);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as StoredPlayer;
  } catch {
    return null;
  }
}

export async function clearApiCaches(): Promise<void> {
  if (typeof caches !== 'undefined') {
    await caches.delete('api-coupon');
  }
}

export async function clearTokens(): Promise<void> {
  Object.values(KEYS).forEach((k) => localStorage.removeItem(k));
  // Batch 143. The token keys were the only ones cleared, so a private league's slug
  // and name outlived a logout on a shared browser and pre-selected for whoever signed
  // in next.
  forgetLeagueContext();
  // Batch 267: a shared phone's next member must not inherit the last one's shortlists.
  forgetShortlists();
  await clearApiCaches();
}

/** Decode JWT payload without verifying — used only to read exp for proactive refresh. */
export function jwtPayload(token: string): Record<string, unknown> | null {
  try {
    const [, b64] = token.split('.');
    return JSON.parse(atob(b64.replace(/-/g, '+').replace(/_/g, '/')));
  } catch {
    return null;
  }
}

/** Returns true if the access token is expired or within 60 s of expiry. */
export function isAccessTokenExpiringSoon(): boolean {
  const token = getAccessToken();
  if (!token) return true;
  const payload = jwtPayload(token);
  if (!payload || typeof payload.exp !== 'number') return true;
  return payload.exp - Date.now() / 1000 < 60;
}

/** Returns true only when the access token has actually passed its expiry. */
export function isAccessTokenExpired(): boolean {
  const token = getAccessToken();
  if (!token) return true;
  const payload = jwtPayload(token);
  if (!payload || typeof payload.exp !== 'number') return true;
  return payload.exp < Date.now() / 1000;
}
