// Cloudflare Worker: по крону вызывает workflow_dispatch в GitHub.
// Секреты (Settings -> Variables and Secrets):
//   GITHUB_REPO     = FeshDragocei/gaming-news-mas
//   WORKFLOW_FILE   = publish-v2.yml
//   GITHUB_TOKEN    = fine-grained PAT, Actions: Read and write

export default {
  async scheduled(event, env, ctx) {
    const repo = env.GITHUB_REPO;
    const workflow = env.WORKFLOW_FILE || "publish-v2.yml";
    if (!repo || !env.GITHUB_TOKEN) {
      console.error("GITHUB_REPO or GITHUB_TOKEN is missing");
      return;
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

    if (response.status !== 204) {
      const text = await response.text();
      console.error("dispatch failed", response.status, text.slice(0, 500));
    }
  },
};
