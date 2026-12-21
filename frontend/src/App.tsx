import { lazy, Suspense } from "react";
import { Routes, Route } from "react-router-dom";
import "./App.css"; // shared styles first, so each page's own styles can override them
import Layout from "./components/Layout";
import Dashboard from "./pages/Dashboard";

// Each page's code is downloaded when it's first opened, so the site starts fast.
const Jobs = lazy(() => import("./pages/Jobs"));
const Pulse = lazy(() => import("./pages/Pulse"));
const Analyze = lazy(() => import("./pages/Analyze"));
const Keywords = lazy(() => import("./pages/Keywords"));
const CoverLetter = lazy(() => import("./pages/CoverLetter"));
const Interview = lazy(() => import("./pages/Interview"));
const Referral = lazy(() => import("./pages/Referral"));
const Templates = lazy(() => import("./pages/Templates"));
const Builder = lazy(() => import("./pages/Builder"));
const Tracker = lazy(() => import("./pages/Tracker"));
const Responses = lazy(() => import("./pages/Responses"));
const ReferralTracker = lazy(() => import("./pages/ReferralTracker"));
const Analytics = lazy(() => import("./pages/Analytics"));
const RecruiterContacts = lazy(() => import("./pages/RecruiterContacts"));
const Journey = lazy(() => import("./journey/Journey"));
const Account = lazy(() => import("./pages/Account"));
const Pricing = lazy(() => import("./pages/Pricing"));
const Legal = lazy(() => import("./pages/Legal"));
// The owner's control panel: its own layout and sign-in, outside the public site's header and footer.
const AdminApp = lazy(() => import("./admin/AdminApp"));
// Dev-only: the journey with fixture responses, for building and screenshots. Not in production builds.
const JourneyHarness = import.meta.env.DEV ? lazy(() => import("./journey/dev/Harness")) : null;

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="jobs" element={<Jobs />} />
        <Route path="pulse" element={<Pulse />} />
        <Route path="analyze" element={<Analyze />} />
        <Route path="keywords" element={<Keywords />} />
        <Route path="cover-letter" element={<CoverLetter />} />
        <Route path="interview" element={<Interview />} />
        <Route path="referral" element={<Referral />} />
        <Route path="templates" element={<Templates />} />
        <Route path="builder" element={<Builder />} />
        <Route path="tracker" element={<Tracker />} />
        <Route path="responses" element={<Responses />} />
        <Route path="referrals" element={<ReferralTracker />} />
        <Route path="analytics" element={<Analytics />} />
        <Route path="contacts" element={<RecruiterContacts />} />
        <Route path="start" element={<Journey />} />
        <Route path="start/:step" element={<Journey />} />
        <Route path="account" element={<Account />} />
        <Route path="pricing" element={<Pricing />} />
        <Route path="terms" element={<Legal page="terms" />} />
        <Route path="privacy" element={<Legal page="privacy" />} />
        <Route path="refunds" element={<Legal page="refunds" />} />
        <Route path="pricing-terms" element={<Legal page="pricing-terms" />} />
        <Route path="contact" element={<Legal page="contact" />} />
        {JourneyHarness && <Route path="__journey/:fixture/:step?" element={<JourneyHarness />} />}
      </Route>
      <Route
        path="admin/*"
        element={
          <Suspense fallback={<div className="page-loading" role="status" aria-label="Loading admin" />}>
            <AdminApp />
          </Suspense>
        }
      />
    </Routes>
  );
}
