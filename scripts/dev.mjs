import { spawn } from "node:child_process";
import path from "node:path";

const pythonCmd = process.platform === "win32" ? "python" : "python3";
const nextBin = path.resolve("node_modules/next/dist/bin/next");

const apiProc = spawn(pythonCmd, ["scripts/dev_api.py"], {
  stdio: "inherit",
});

const nextProc = spawn(process.execPath, [nextBin, "dev"], {
  stdio: "inherit",
});

function shutdown(code = 0) {
  if (!apiProc.killed) apiProc.kill();
  if (!nextProc.killed) nextProc.kill();
  process.exit(code);
}

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));
apiProc.on("exit", (code) => {
  if (code && code !== 0) shutdown(code);
});
nextProc.on("exit", (code) => shutdown(code ?? 0));
