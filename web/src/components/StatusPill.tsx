import { STATUS_LABEL, tone } from "../format";
import type { Status } from "../types";

export function StatusPill({ status }: { status: Status }) {
  const t = tone(status);
  return (
    <span className={`pill pill-${t}`}>
      <span className="pill-dot" aria-hidden />
      {STATUS_LABEL[status] ?? status}
    </span>
  );
}
