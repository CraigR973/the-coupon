import { useAuth } from '@/contexts/AuthContext';
import { LongPinForm } from './LongPinForm';
import { Button } from './ui/button';
import { Card, CardContent, CardHeader, CardTitle } from './ui/card';

/**
 * Stands in front of the whole app until the site admin's account has a longer PIN (Batch 303).
 *
 * Shown on whatever address was opened and in place of it, so the page asked for is what
 * appears once the PIN is changed. The API refuses this account's admin work until then
 * whatever is on screen; this is how its owner puts that right.
 *
 * It cannot hold somebody whose PIN is already fine. The API's answer decides, and it is asked
 * again whenever a change might have landed without this phone hearing so.
 */
export function LongerPinGate() {
  const { player, login, logout, updatePlayer, refreshPinRule } = useAuth();

  async function openTheApp(newPin: string) {
    try {
      // Changing a PIN ends every session, this one included, so start a new one with it.
      await login(player?.displayName ?? '', newPin);
    } catch {
      // The PIN is set. Let the app open on the time this session has left; it asks for the
      // new PIN after that.
      updatePlayer({ mustChooseLongerPin: false });
    }
  }

  return (
    <main
      className="min-h-screen bg-bg flex items-center justify-center p-4 pt-safe pb-safe"
      data-testid="longer-pin-gate"
    >
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle as="h1" className="text-center text-text-primary">Choose a longer PIN</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <p className="text-sm text-text-secondary font-sans">
            This account can record money and reset other people's PINs, so its PIN needs 6 to 12 digits.
          </p>
          <LongPinForm onChanged={openTheApp} onUnconfirmed={refreshPinRule} className="w-full" />
          <Button type="button" variant="outline" className="w-full" onClick={() => void logout()}>
            Log out
          </Button>
        </CardContent>
      </Card>
    </main>
  );
}
