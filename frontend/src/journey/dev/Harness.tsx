// DEV ONLY (see App.tsx): the real journey screens, answered by fixtures for the endpoints the
// server doesn't have yet. Own storage key, so it never touches the real `landed:journey`.
import { useLayoutEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { transport } from "../../journeyApi";
import { useResume } from "../../context/ResumeContext";
import Journey from "../Journey";
import { fixtureFetch } from "./fixtures";

export default function Harness() {
  const { fixture = "full" } = useParams();
  const { resume } = useResume();
  const [ready, setReady] = useState(false);
  useLayoutEffect(() => {
    const real = transport.fetch;
    transport.fetch = fixtureFetch(fixture, (u, i) => fetch(u, i));
    setReady(true);
    return () => {
      transport.fetch = real;
    };
  }, [fixture]);
  const wrongFile = resume && !/r01-data-junior/.test(resume.filename);
  return (
    <>
      <p className="jy-note is-pending" role="note" style={{ marginTop: -12 }}>
        Development harness: fixture responses for endpoints not yet on the server (fixture “{fixture}”).
        {wrongFile && " Line numbers assume the synthetic r01-data-junior resume; another resume will mark the wrong lines."}
      </p>
      {ready && <Journey base={`/__journey/${fixture}`} storageKey={`landed:journey:harness:${fixture}`} />}
    </>
  );
}
