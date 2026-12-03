import path from "node:path";
import { fileURLToPath, URL } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";


const agentServerProxy = {
  "/agent-api": {
    target: "http://localhost:2024",
    changeOrigin: true,
    rewrite: (requestPath: string) => requestPath.replace(/^\/agent-api/, ""),
  },
};

export default defineConfig({
  plugins: [react()],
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
