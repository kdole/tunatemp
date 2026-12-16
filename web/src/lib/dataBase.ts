// Where the app reads its data from.

export const PUBLIC_DATA = "https://data.tunatemp.com/";
const LOCAL_HOSTS = ["localhost", "127.0.0.1", "[::1]"];

/**
 * `?data=<url>` points a *local* copy of the app at other data (e.g. `tunatemp serve`). The public
 * site ignores it: otherwise anyone could send a tunatemp.com link that shows their data as ours
 * (ADR-039). index.html repeats this rule for its early latest.json request; keep them the same.
 */
export function dataBase(page: { hostname: string; search: string }, fallback = PUBLIC_DATA): string {
  const asked = LOCAL_HOSTS.includes(page.hostname) ? new URLSearchParams(page.search).get("data") : null;
  return asked ?? fallback;
}
