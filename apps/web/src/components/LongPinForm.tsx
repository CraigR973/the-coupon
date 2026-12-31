import { useId, useState } from 'react';
import { ApiError, NetworkError, changePin } from '@/lib/api';
import { longPinRefusal, rememberLongPinChoice } from '@/lib/pin';
import { LongPinField } from './PinEntry';
import { Button } from './ui/button';
import { Label } from './ui/label';

function messageFor(error: unknown): string {
  if (error instanceof NetworkError) {
    return 'Could not reach the server. Check your connection and try again.';
  }
  if (error instanceof ApiError) {
    if (error.status === 429) {
      return 'Too many attempts just now. Wait a few minutes and try again.';
    }
    if (error.status === 401 || error.status === 422) return error.detail;
  }
  return 'Could not set that PIN.';
}

interface Props {
  /** The change is made. The form keeps saying "Saving…" until this settles. */
  onChanged: (newPin: string) => Promise<void> | void;
  /** The API did not say it was made, which is not the same as it not having been. */
  onUnconfirmed?: () => Promise<void>;
  className?: string;
}

/**
 * The site admin changes the PIN on their own account (Batch 303): on the screen that insists
 * on it, and later in Settings.
 *
 * The new PIN is asked for twice in both places. Nobody else can reset this account, so a
 * mistyped PIN that nobody saw would mean recovering it by hand.
 */
export function LongPinForm({ onChanged, onUnconfirmed, className }: Props) {
  const id = useId();
  const [currentPin, setCurrentPin] = useState('');
  const [newPin, setNewPin] = useState('');
  const [confirmPin, setConfirmPin] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    // Everything the phone can judge is judged here first: the API allows three tries an hour,
    // and a slip of the thumb should not cost one.
    const refusal =
      longPinRefusal(newPin) ??
      (newPin === currentPin ? 'New PIN must differ from current PIN.' : null) ??
      (newPin !== confirmPin ? 'Those two PINs are different.' : null);
    setError(refusal ?? '');
    if (refusal) return;

    setSaving(true);
    try {
      await changePin(currentPin, newPin);
      rememberLongPinChoice(true);
      await onChanged(newPin);
      setNewPin('');
      setConfirmPin('');
    } catch (err) {
      setError(messageFor(err));
      await onUnconfirmed?.();
    }
    setCurrentPin('');
    setSaving(false);
  }

  const fields = [
    { label: 'Current PIN', value: currentPin, onChange: setCurrentPin, autoComplete: 'current-password' },
    { label: 'New PIN', value: newPin, onChange: setNewPin, autoComplete: 'new-password' },
    { label: 'Confirm new PIN', value: confirmPin, onChange: setConfirmPin, autoComplete: 'new-password' },
  ];

  return (
    <form className="space-y-4" onSubmit={(event) => void handleSubmit(event)}>
      {fields.map(({ label, value, onChange, autoComplete }, i) => (
        <div key={label} className="space-y-1">
          <Label htmlFor={`${id}-${i}`}>{label}</Label>
          <LongPinField
            id={`${id}-${i}`}
            label={label}
            value={value}
            onChange={onChange}
            autoComplete={autoComplete}
          />
        </div>
      ))}
      {error && <p role="alert" className="text-xs text-error font-sans">{error}</p>}
      <Button
        type="submit"
        className={className}
        disabled={saving || currentPin.length < 4 || !newPin || !confirmPin}
      >
        {saving ? 'Saving…' : 'Change PIN'}
      </Button>
    </form>
  );
}
