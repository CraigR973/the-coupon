import { useState } from 'react';
import { readLongPinChoice, rememberLongPinChoice } from '@/lib/pin';

export interface LongPinChoice {
  /** This phone asks for a PIN in one field rather than four boxes. */
  long: boolean;
  toggle: () => void;
}

/** Which way this phone asks for a PIN somebody already has, and the switch between them. */
export function useLongPinChoice(): LongPinChoice {
  const [long, setLong] = useState(readLongPinChoice);
  return {
    long,
    toggle: () => {
      rememberLongPinChoice(!long);
      setLong(!long);
    },
  };
}
