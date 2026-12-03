import { useLocation, useNavigate } from "react-router-dom";
import { useResume } from "../context/ResumeContext";

// Pages that use the resume themselves: uploading there keeps you on the page.
// Anywhere else, uploading takes you to your ATS score.
const STAY = ["/jobs", "/keywords", "/cover-letter", "/interview"];

export function useUpload() {
  const { uploadFile } = useResume();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  return (file: File) => {
    uploadFile(file);
    if (!STAY.includes(pathname)) navigate("/analyze");
  };
}
