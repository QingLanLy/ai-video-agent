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

function serveFinalAsset(
  request: IncomingMessage,
  response: ServerResponse,
  next: () => void,
) {
  const pathname = new URL(request.url ?? "/", "http://localhost").pathname;
  if (!pathname.startsWith("/final-assets/")) {
    next();
    return;
  }

  const match = pathname.match(
    /^\/final-assets\/([0-9a-f]{32})\/(final\.mp4)$/,
  );
  if (!match) {
    response.statusCode = 400;
    response.end("最终视频路径不合法");
    return;
  }

  const [, runId, filename] = match;
  const filePath = path.join(runsRoot, runId, "video-project", "output", filename);
  if (!fs.existsSync(filePath) || !fs.statSync(filePath).isFile()) {
    response.statusCode = 404;
    response.end("最终视频不存在");
    return;
  }

  const size = fs.statSync(filePath).size;
  const range = request.headers.range;
  response.setHeader("Content-Type", "video/mp4");
  response.setHeader("Accept-Ranges", "bytes");
  response.setHeader("Cache-Control", "no-store");

  if (!range) {
    response.statusCode = 200;
    response.setHeader("Content-Length", size);
    if (request.method === "HEAD") {
      response.end();
      return;
    }
    fs.createReadStream(filePath).pipe(response);
    return;
  }

  const rangeMatch = range.match(/^bytes=(\d*)-(\d*)$/);
  if (!rangeMatch) {
    response.statusCode = 416;
    response.setHeader("Content-Range", `bytes */${size}`);
    response.end();
    return;
  }
  let start: number;
  let end: number;
  if (!rangeMatch[1]) {
    const suffixLength = Number(rangeMatch[2]);
    if (!suffixLength) {
      response.statusCode = 416;
      response.setHeader("Content-Range", `bytes */${size}`);
      response.end();
      return;
    }
    start = Math.max(size - suffixLength, 0);
    end = size - 1;
  } else {
    start = Number(rangeMatch[1]);
    end = rangeMatch[2] ? Math.min(Number(rangeMatch[2]), size - 1) : size - 1;
  }
  if (start > end || start >= size) {
    response.statusCode = 416;
    response.setHeader("Content-Range", `bytes */${size}`);
    response.end();
    return;
  }

  response.statusCode = 206;
  response.setHeader("Content-Range", `bytes ${start}-${end}/${size}`);
  response.setHeader("Content-Length", end - start + 1);
  if (request.method === "HEAD") {
    response.end();
    return;
  }
  fs.createReadStream(filePath, { start, end }).pipe(response);
}

function courseAssetsPlugin(): Plugin {
  return {
    name: "course-run-assets",
    configureServer(server) {
      server.middlewares.use(serveReviewAsset);
      server.middlewares.use(serveFinalAsset);
    },
    configurePreviewServer(server) {
      server.middlewares.use(serveReviewAsset);
      server.middlewares.use(serveFinalAsset);
    },
  };
}

export default defineConfig({
  plugins: [react(), courseAssetsPlugin()],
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
