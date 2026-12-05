import { lazy } from "react";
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
const Templates = lazy(() => import("./pages/Templates"));
const Builder = lazy(() => import("./pages/Builder"));
const Tracker = lazy(() => import("./pages/Tracker"));
const Journey = lazy(() => import("./journey/Journey"));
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
        <Route path="templates" element={<Templates />} />
        <Route path="builder" element={<Builder />} />
        <Route path="tracker" element={<Tracker />} />
        <Route path="start" element={<Journey />} />
        <Route path="start/:step" element={<Journey />} />
        {JourneyHarness && <Route path="__journey/:fixture/:step?" element={<JourneyHarness />} />}
      </Route>
    </Routes>
  );
}
