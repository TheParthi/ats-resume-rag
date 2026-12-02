import { useEffect, useState } from "react";

/** The current time, re-read every `everyMs` (default one minute). The timer is cleared on unmount. */
export function useNow(everyMs = 60_000): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), everyMs);
    return () => clearInterval(t);
  }, [everyMs]);
  return now;
}
