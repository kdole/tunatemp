export interface Env {
  GITHUB_REPO: string;
  WORKFLOW_FILE: string;
  GITHUB_REF: string;
  GITHUB_DISPATCH_TOKEN: string;
}

/** Ask GitHub Actions to run the pipeline workflow (workflow_dispatch). */
export async function dispatch(env: Env, fetchFn: typeof fetch = fetch): Promise<void> {
  const url = `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${env.WORKFLOW_FILE}/dispatches`;
  const res = await fetchFn(url, {
    method: "POST",
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${env.GITHUB_DISPATCH_TOKEN}`,
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "tunatemp-dispatch",
    },
    body: JSON.stringify({ ref: env.GITHUB_REF }),
  });
  if (!res.ok) {
    // Throwing marks the cron invocation as failed in the Cloudflare dashboard.
    throw new Error(`workflow_dispatch failed: ${res.status} ${await res.text()}`);
  }
  console.log(`dispatched ${env.WORKFLOW_FILE} on ${env.GITHUB_REPO}@${env.GITHUB_REF}: ${res.status}`);
}

export default {
  async scheduled(_controller: ScheduledController, env: Env, ctx: ExecutionContext) {
    ctx.waitUntil(dispatch(env));
  },
} satisfies ExportedHandler<Env>;
