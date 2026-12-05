import { useId, type ReactNode } from "react";

/** A labelled form field for the builder. The label is tied to the control through a generated id. */
export function Field({
  label,
  hint,
  className,
  children,
}: {
  label: string;
  hint?: ReactNode;
  className?: string;
  children: (id: string) => ReactNode;
}) {
  const id = useId();
  return (
    <div className={"bd-field" + (className ? " " + className : "")}>
      <label htmlFor={id}>{label}</label>
      {children(id)}
      {hint && <p className="bd-field-hint">{hint}</p>}
    </div>
  );
}
