import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// public/ (including public/data, written by the publish_site DAG) is copied into dist/ as-is.
export default defineConfig({
  plugins: [react()],
});
