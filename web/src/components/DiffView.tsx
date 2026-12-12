import { useMemo, useState } from "react";
import { parseDiff } from "../diff";

export function DiffView({ diff }: { diff: string }) {
  const files = useMemo(() => parseDiff(diff), [diff]);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  if (!files.length) return <p className="empty">No changes yet.</p>;
  return (
    <div className="diff">
      {files.map((f) => (
        <section key={f.path} className="diff-file">
          <button
            className="diff-file-head"
            onClick={() => setCollapsed((c) => ({ ...c, [f.path]: !c[f.path] }))}
            aria-expanded={!collapsed[f.path]}
          >
            <span className="chev">{collapsed[f.path] ? "▸" : "▾"}</span>
            <code className="diff-path">{f.path}</code>
            {f.status !== "modified" && <span className={`tag tag-${f.status}`}>{f.status}</span>}
            <span className="diff-stat">
              <span className="add">+{f.additions}</span> <span className="del">−{f.deletions}</span>
            </span>
          </button>
          {!collapsed[f.path] && (
            <table className="diff-table">
              <tbody>
                {f.lines.map((l, i) =>
                  l.kind === "hunk" ? (
                    <tr key={i} className="ln-hunk">
                      <td colSpan={3}>{l.text}</td>
                    </tr>
                  ) : (
                    <tr key={i} className={`ln-${l.kind}`}>
                      <td className="ln-no">{l.oldNo ?? ""}</td>
                      <td className="ln-no">{l.newNo ?? ""}</td>
                      <td className="ln-code">
                        <span className="ln-sign">{l.kind === "add" ? "+" : l.kind === "del" ? "−" : " "}</span>
                        {l.text}
                      </td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          )}
        </section>
      ))}
    </div>
  );
}
