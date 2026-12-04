import { Config } from "@remotion/cli/config";
import * as fs from "fs";
import * as path from "path";

Config.setVideoImageFormat("jpeg");
Config.setOverwriteOutput(true);
Config.setChromiumOpenGlRenderer("angle");

// Resolve headless Chrome SECARA DINAMIS (4 Des 2026): Remotion tidak
// mem-bundel Chrome di image HAFIZTECH — pakai Chromium Playwright yang
// sudah terpasang. Jalur revisi (chromium-XXXX) dan nama subdir
// (chrome-linux vs chrome-linux64) BERUBAH antar rilis Playwright, jadi
// jangan hardcode: cari biner yang benar-benar ada di disk.
// Urutan: env REMOTION_CHROMIUM_EXECUTABLE -> PLAYWRIGHT_BROWSERS_PATH
// -> ~/.cache/ms-playwright -> /ms-playwright. Bila tidak ketemu, biarkan
// Remotion memakai default-nya (browser ensure).
function resolveChromiumExecutable(): string | null {
  const fromEnv = process.env.REMOTION_CHROMIUM_EXECUTABLE;
  if (fromEnv && fs.existsSync(fromEnv)) {
    return fromEnv;
  }
  const roots = [
    process.env.PLAYWRIGHT_BROWSERS_PATH,
    process.env.HOME ? path.join(process.env.HOME, ".cache", "ms-playwright") : "",
    "/ms-playwright",
  ].filter(Boolean) as string[];
  for (const root of roots) {
    let dirs: string[] = [];
    try {
      dirs = fs
        .readdirSync(root)
        .filter((d) => d.startsWith("chromium-") && !d.includes("headless_shell"))
        .sort()
        .reverse();
    } catch {
      continue;
    }
    for (const d of dirs) {
      for (const sub of ["chrome-linux64", "chrome-linux"]) {
        const cand = path.join(root, d, sub, "chrome");
        if (fs.existsSync(cand)) {
          return cand;
        }
      }
    }
  }
  return null;
}

const chromiumExecutable = resolveChromiumExecutable();
if (chromiumExecutable) {
  // API Remotion 4 memakai setBrowserExecutable (nama lama tidak ada).
  Config.setBrowserExecutable(chromiumExecutable);
}
