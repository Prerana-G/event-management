import type React from "react";
import { group } from "./data";
export const go = (path: string) => {
  location.hash = path;
};
export const message = (e: unknown) =>
  e instanceof Error ? e.message : String(e);
export function Mark() {
  return (
    <span className="mark" aria-hidden="true">
      <i />
      <i />
      <i />
    </span>
  );
}
export function Badge({ status }: { status: string }) {
  return (
    <span className={"badge b" + group(status).split(" ")[0]}>
      <i />
      {status}
    </span>
  );
}
export function Label({ children }: { children: React.ReactNode }) {
  return <span className="label">{children}</span>;
}
