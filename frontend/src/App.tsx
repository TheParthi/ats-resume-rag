import { Routes, Route } from "react-router-dom";
import Layout from "./components/Layout";
import Dashboard from "./pages/Dashboard";
import Analyze from "./pages/Analyze";
import Keywords from "./pages/Keywords";
import CoverLetter from "./pages/CoverLetter";
import Interview from "./pages/Interview";
import Templates from "./pages/Templates";
import Builder from "./pages/Builder";
import Tracker from "./pages/Tracker";
import Jobs from "./pages/Jobs";
import Pulse from "./pages/Pulse";
import "./App.css";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="jobs" element={<Jobs />} />
        <Route path="pulse" element={<Pulse />} />
        <Route path="analyze"element={<Analyze />} />
        <Route path="keywords" element={<Keywords />} />
        <Route path="cover-letter" element={<CoverLetter />} />
        <Route path="interview" element={<Interview />} />
        <Route path="templates" element={<Templates />} />
        <Route path="builder" element={<Builder />} />
        <Route path="tracker" element={<Tracker />} />
      </Route>
    </Routes>
  );
}
