import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Django serves the built files at this address, behind its login: backend/app/dashboard.py.
export default defineConfig({ base: "/dashboard/", plugins: [react()] });
