// Where the backend lives. Local development needs no setup; a hosted site sets
// VITE_API_BASE (e.g. in Vercel → Settings → Environment Variables).
export const API_BASE: string = (
  (import.meta.env?.VITE_API_BASE as string | undefined) || "http://localhost:8000"
).replace(/\/+$/, "");
