import { Check } from 'lucide-react';
import type { LongPinChoice } from '@/hooks/useLongPinChoice';
import { LONG_PIN_MAX } from '@/lib/pin';
import { cn } from '@/lib/utils';
import { PinInput } from './PinInput';
import { Input } from './ui/input';

interface LongPinFieldProps {
  id?: string;
  value: string;
  onChange: (pin: string) => void;
  label: string;
  autoComplete?: string;
}

/** One field for a PIN of up to twelve digits, for the account whose PIN is not four. */
export function LongPinField({
  id,
  value,
  onChange,
  label,
  autoComplete = 'current-password',
}: LongPinFieldProps) {
  return (
    <Input
      id={id}
      type="password"
      inputMode="numeric"
      autoComplete={autoComplete}
      aria-label={label}
      value={value}
      // Trimmed here rather than with `maxLength`, which would cut a pasted "123 456" short
      // before its space is taken out.
      onChange={(e) => onChange(e.target.value.replace(/\D/g, '').slice(0, LONG_PIN_MAX))}
      className="font-mono tracking-widest"
    />
  );
}

interface LongPinLinkProps {
  onChange: (pin: string) => void;
  choice: LongPinChoice;
}

/** Swaps the four boxes for the single field, and back. What was typed goes with them. */
export function LongPinLink({ onChange, choice }: LongPinLinkProps) {
  return (
    <button
      type="button"
      aria-pressed={choice.long}
      onClick={() => {
        onChange('');
        choice.toggle();
      }}
      className={cn(
        'inline-flex min-h-11 items-center gap-1 text-left text-xs font-sans transition-colors',
        'rounded-sm focus-visible:outline-hidden focus-visible:shadow-glow',
        choice.long ? 'text-text-primary' : 'text-text-muted hover:text-text-primary',
      )}
    >
      {choice.long && <Check size={14} aria-hidden />}
      My PIN is longer than 4 digits
    </button>
  );
}

interface PinEntryProps extends LongPinLinkProps {
  /** The single field's id, for a visible label. The four boxes name themselves. */
  id?: string;
  value: string;
  label?: string;
  /** Leave the link out, for a screen that puts it further down (sign-in). */
  withoutLink?: boolean;
}

/**
 * The PIN somebody already has, wherever it is asked for: four boxes, or one field for a
 * longer PIN (Batch 303).
 *
 * Everybody gets the same boxes and the same small link, whoever they say they are. One
 * account's PIN is longer, and a screen that knew that before the sign-in would be telling a
 * stranger which account it is.
 */
export function PinEntry({
  id,
  value,
  onChange,
  choice,
  label = 'PIN',
  withoutLink = false,
}: PinEntryProps) {
  return (
    <div>
      {choice.long ? (
        <LongPinField id={id} value={value} onChange={onChange} label={label} />
      ) : (
        <PinInput value={value} onChange={onChange} maxLength={4} label={label} />
      )}
      {!withoutLink && <LongPinLink onChange={onChange} choice={choice} />}
    </div>
  );
}
