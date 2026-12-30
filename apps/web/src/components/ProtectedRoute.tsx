import { Navigate, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useState } from 'react';
import { useAuth } from '../contexts/AuthContext';
import { detectStandalone } from '../hooks/useInstallPrompt';
import { useLongPinChoice } from '../hooks/useLongPinChoice';
import { PIN_NOT_SET } from '../lib/api';
import { isAddressedGamePath } from '../lib/leagues';
import { Button } from './ui/button';
import { Card, CardContent, CardHeader, CardTitle } from './ui/card';
import { LongerPinGate } from './LongerPinGate';
import { PinEntry } from './PinEntry';

interface Props {
  requireAdmin?: boolean;
}

export function ProtectedRoute({ requireAdmin = false }: Props) {
  const { player, sessionUnlockRequired, sessionResuming } = useAuth();
  const { pathname, search, hash } = useLocation();

  // Batch 123. The stored refresh token is being spent for a new pair. Showing the PIN
  // screen for the moment that takes would ask for a credential that is about to be
  // unnecessary — and on a griefed account, one that is about to be refused.
  if (sessionResuming) {
    return <ResumingSession />;
  }

  if (sessionUnlockRequired) {
    return <PinUnlockGate />;
  }

  if (!player) {
    // Batch 118. A cold visit to the root in a *browser* is somebody meeting the product
    // for the first time — the invite message sends them here — and a login form is not a
    // statement of what the app is. Desktop had nothing else: the mobile install gate
    // returns null off a phone, so a desktop visitor landed on the sign-in screen with no
    // explanation anywhere.
    //
    // Deliberately not for an installed app: a standalone session that has expired belongs
    // at the sign-in form, not at a page telling its owner to install what they already
    // have. And deliberately only for "/" — a deep link into the app is a returning member
    // and still goes to login, where `next` can bring them back.
    if (pathname === '/' && !detectStandalone()) {
      return <Navigate to="/welcome" replace />;
    }
    const addressed = isAddressedGamePath(pathname);
    return <Navigate to={addressed ? `/login?next=${encodeURIComponent(pathname + search + hash)}` : '/login'} replace />;
  }

  // Batch 303. Only ever true for the site admin's own account, and only until its PIN is
  // longer. In place of the page rather than a redirect, so the address opened survives it.
  if (player.mustChooseLongerPin) {
    return <LongerPinGate />;
  }

  if (requireAdmin && player.role !== 'admin') {
    return <Navigate to="/" replace />;
  }

  return <Outlet />;
}

function ResumingSession() {
  return (
    <main
      className="min-h-screen bg-bg flex flex-col items-center justify-center p-4 pt-safe pb-safe"
      data-testid="session-resuming"
    >
      <p role="status" className="font-sans text-sm text-text-secondary">
        Resuming your session…
      </p>
    </main>
  );
}

function PinUnlockGate() {
  const { isLoading, logout, player, sessionUnlockError, unlockStoredSession } = useAuth();
  const navigate = useNavigate();
  const [pin, setPin] = useState('');
  const pinChoice = useLongPinChoice();

  const handleUnlock = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      await unlockStoredSession(pin);
    } catch (err) {
      // Their PIN was cleared while this session sat saved on the device. The stored
      // refresh token is already revoked, so there is nothing here to unlock — send them
      // to choose a new PIN rather than leaving them retyping one that no longer exists.
      if (err instanceof Error && err.message === PIN_NOT_SET) {
        navigate(`/set-pin?name=${encodeURIComponent(player?.displayName ?? '')}`, {
          replace: true,
        });
        return;
      }
      setPin('');
    }
  };

  return (
    <div className="min-h-screen bg-bg flex items-center justify-center p-4 pt-safe pb-safe">
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle className="text-center text-text-primary">Unlock The Coupon</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <p className="text-sm text-text-secondary font-sans text-center">
            Re-enter your PIN to reopen this saved session.
          </p>

          {player && (
            <p className="text-xs text-text-muted font-sans text-center">
              Signed in as <span className="font-semibold text-text-primary">{player.displayName}</span> — not you?{' '}
              <button
                type="button"
                className="text-primary underline-offset-2 hover:underline"
                onClick={() => void logout()}
              >
                Log out
              </button>
            </p>
          )}

          {sessionUnlockError && (
            <p role="alert" className="rounded-md border border-warning/30 bg-warning/[0.08] dark:bg-warning/15 px-3 py-2 text-xs text-text-primary font-sans">
              {sessionUnlockError}
            </p>
          )}

          <form className="space-y-4" onSubmit={(event) => void handleUnlock(event)}>
            <PinEntry value={pin} onChange={setPin} choice={pinChoice} />
            <Button type="submit" className="w-full" disabled={isLoading || pin.length < 4}>
              {isLoading ? 'Checking…' : 'Unlock with PIN'}
            </Button>
          </form>

          <Button type="button" variant="outline" className="w-full" onClick={() => navigate('/login', { replace: true })}>
            Sign in another way
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
