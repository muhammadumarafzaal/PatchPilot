import { describe, expect, it } from "vitest";
import { parseDiff } from "./diff";

const DIFF = `diff --git a/pkg/days.py b/pkg/days.py
index 1..2 100644
--- a/pkg/days.py
+++ b/pkg/days.py
@@ -3,3 +3,3 @@ def f():
 def is_weekend(day):
-    return day.weekday() >= 6
+    return day.weekday() >= 5
 
diff --git a/new.py b/new.py
new file mode 100644
--- /dev/null
+++ b/new.py
@@ -0,0 +1 @@
+x = 1
`;

describe("parseDiff", () => {
  it("splits files and counts changes", () => {
    const files = parseDiff(DIFF);
    expect(files.map((f) => [f.path, f.status, f.additions, f.deletions])).toEqual([
      ["pkg/days.py", "modified", 1, 1],
      ["new.py", "added", 1, 0],
    ]);
  });

  it("numbers lines from hunk headers", () => {
    const [first] = parseDiff(DIFF);
    const del = first.lines.find((l) => l.kind === "del")!;
    const add = first.lines.find((l) => l.kind === "add")!;
    expect([del.oldNo, add.newNo]).toEqual([4, 4]);
  });

  it("handles an empty diff", () => {
    expect(parseDiff("")).toEqual([]);
  });
});
