// Cloudflare Worker: cron + manual trigger -> GitHub workflow_dispatch.
// Settings -> Variables and Secrets:
//   GITHUB_REPO    = FeshDragocei/gaming-news-mas
//   WORKFLOW_FILE  = publish-v2.yml
//   GITHUB_TOKEN   = fine-grained PAT, Actions: Read and write (Secret)
//   TEST_KEY       = random long string for manual test (Secret)
//
// Manual test: open https://<worker>.workers.dev/?key=<TEST_KEY>

async function dispatch(env) {
  const repo = env.GITHUB_REPO;
  const workflow = env.WORKFLOW_FILE || "publish-v2.yml";
  if (!repo || !env.GITHUB_TOKEN) {
    return { ok: false, status: 0, text: "GITHUB_REPO or GITHUB_TOKEN is missing" };
  }

  const url =
    `https://api.github.com/repos/${repo}/actions/workflows/${workflow}/dispatches`;
  const response = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "gaming-news-cron",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      ref: "main",
      inputs: { dry_run: "false" },
    }),
  });

  if (response.status === 204) {
    return { ok: true, status: 204, text: "" };
  }
  const text = await response.text();
  return { ok: false, status: response.status, text };
}

export default {
  async scheduled(event, env, ctx) {
    const result = await dispatch(env);
    if (!result.ok) {
      console.error("dispatch failed", result.status, result.text.slice(0, 500));
    }
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    if (!env.TEST_KEY || url.searchParams.get("key") !== env.TEST_KEY) {
      return new Response("Not found", { status: 404 });
    }
    const result = await dispatch(env);
    if (result.ok) {
      return new Response("dispatched", { status: 200 });
    }
    return new Response(
      `failed ${result.status}: ${result.text}`.slice(0, 1000),
      { status: 502 },
    );
  },
};
