// Live refresh (ADR-035): which run to show when a newer manifest arrives while the page is open.

import type { Manifest } from "./manifest";

export interface Followed {
  index: number; // the run to show in the new manifest
  changed: boolean; // its files differ from what's on screen: redraw
}

/**
 * Keep the viewer on the same run across a manifest refresh.
 *
 * On the latest run (index 0), follow the latest. On an older run the user picked, stay on it
 * (found by its data hour, since new runs push it down the list); if it has been pruned, fall back
 * to the latest. A run is identified by its `prefix`, which includes its publish time, so a
 * same-hour re-run counts as a change.
 */
export function followRun(old: Manifest, index: number, next: Manifest): Followed {
  const viewed = old.runs[index];
  if (!next.runs.length) return { index: 0, changed: !!viewed };
  if (index > 0 && viewed) {
    const j = next.runs.findIndex((r) => r.t === viewed.t);
    if (j >= 0) return { index: j, changed: next.runs[j].prefix !== viewed.prefix };
  }
  return { index: 0, changed: next.runs[0].prefix !== viewed?.prefix };
}
