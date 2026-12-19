import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { ResumeProvider } from "./context/ResumeContext";
import { AuthProvider } from "./auth/AuthContext";
import { installApiFetch } from "./auth/apiFetch";
import "./fonts.css";
import "./index.css";
import App from "./App";

// A page left open across a site update may ask for files that no longer exist: reload
// once to get the new version (at most once a minute, so it can never loop).
window.addEventListener("vite:preloadError", (e) => {
  const last = Number(sessionStorage.getItem("reloaded-at") ?? 0);
  if (Date.now() - last < 60_000) return;
  e.preventDefault();
  sessionStorage.setItem("reloaded-at", String(Date.now()));
  window.location.reload();
});

// Sign-in cookie + CSRF token on every call to our API (see auth/apiFetch.ts). Before anything renders.
installApiFetch();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <ResumeProvider>
          <App />
        </ResumeProvider>
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>
);
