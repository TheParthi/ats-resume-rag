// The resume carried forward from the optimise step: the accepted optimised version when there
// is one, else the original mapped into builder shape by the server (fetched once, then kept).
import { useEffect, useState } from "react";
import { useResume } from "../context/ResumeContext";
import { NotAvailable, failMessage, toStructured, type StructuredResume } from "../journeyApi";
import { useJourney } from "./state";

export function useCarried(): {
  resume: StructuredResume | null;
  version: "optimized" | "original";
  state: "ready" | "loading" | "unavailable" | "error";
  error: string | null;
  retry: () => void;
} {
  const { doc } = useResume();
  const { s, update } = useJourney();
  const optimized = s.versions.optimized;
  const original = s.versions.original;
  const [state, setState] = useState<"ready" | "loading" | "unavailable" | "error">(optimized || original ? "ready" : "loading");
  const [error, setError] = useState<string | null>(null);
  const [tries, setTries] = useState(0);

  useEffect(() => {
    if (optimized || original || !doc) return;
    let alive = true;
    setState("loading");
    toStructured(doc)
      .then((r) => {
        if (!alive) return;
        update((p) => ({ ...p, versions: { ...p.versions, original: r } }));
        setState("ready");
      })
      .catch((e) => {
        if (!alive) return;
        if (e instanceof NotAvailable) setState("unavailable");
        else {
          setError(failMessage(e));
          setState("error");
        }
      });
    return () => {
      alive = false;
    };
  }, [optimized, original, doc, update, tries]);

  return {
    resume: optimized ?? original,
    version: optimized ? "optimized" : "original",
    state: optimized || original ? "ready" : state,
    error,
    retry: () => setTries((n) => n + 1),
  };
}
