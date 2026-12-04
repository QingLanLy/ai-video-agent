import fs from "node:fs";
import type { IncomingMessage, ServerResponse } from "node:http";
import path from "node:path";
import { fileURLToPath, URL } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";


const agentServerProxy = {
  "/agent-api": {
    target: "http://localhost:2024",
    changeOrigin: true,
    rewrite: (requestPath: string) => requestPath.replace(/^\/agent-api/, ""),
  },
};

const projectRoot = path.resolve(fileURLToPath(new URL("..", import.meta.url)));
const runsRoot = path.join(projectRoot, "var", "runs");

function serveReviewAsset(
  request: IncomingMessage,
  response: ServerResponse,
  next: () => void,
) {
  const pathname = new URL(request.url ?? "/", "http://localhost").pathname;
  if (!pathname.startsWith("/review-assets/")) {
    next();
    return;
  }

  const match = pathname.match(
    /^\/review-assets\/([0-9a-f]{32})\/(frame-\d{2}\.png)$/,
  );
  if (!match) {
    response.statusCode = 400;
    response.end("审核截图路径不合法");
    return;
  }

  const [, runId, filename] = match;
  const filePath = path.join(runsRoot, runId, "review", filename);
  if (!fs.existsSync(filePath) || !fs.statSync(filePath).isFile()) {
    response.statusCode = 404;
    response.end("审核截图不存在");
    return;
  }

  response.statusCode = 200;
  response.setHeader("Content-Type", "image/png");
  response.setHeader("Cache-Control", "no-store");
  fs.createReadStream(filePath).pipe(response);
}

function reviewAssetsPlugin(): Plugin {
  return {
    name: "course-review-assets",
    configureServer(server) {
      server.middlewares.use(serveReviewAsset);
    },
    configurePreviewServer(server) {
      server.middlewares.use(serveReviewAsset);
    },
  };
}

export default defineConfig({
  plugins: [react(), reviewAssetsPlugin()],
  resolve: {
    alias: {
      "@": path.resolve(fileURLToPath(new URL(".", import.meta.url)), "src"),
    },
  },
  server: {
    port: 5173,
    strictPort: true,
    // Agent Server 会持续改写 var/runs。忽略这些文件，避免任务运行过程中
    // Vite 热更新把正在等待结果的课堂页面重新加载。
    watch: {
      ignored: ["**/var/runs/**", "**/.langgraph_api/**"],
    },
    proxy: agentServerProxy,
  },
  preview: {
    port: 4173,
    strictPort: true,
    proxy: agentServerProxy,
  },
});
