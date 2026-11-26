// Builds the dashboard assets into frontend/dist/:
//   dashboard.js   Alpine.js + Apache ECharts (tree-shaken) + Lucide icons, one minified IIFE
//   dashboard.css  Tailwind CSS v4 output + the variable fonts inlined as base64 woff2
// Python (signal_engine/report.py) inlines both into one self-contained HTML file.
import { build } from "esbuild";
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync, mkdirSync, unlinkSync } from "node:fs";

mkdirSync("dist", { recursive: true });

await build({
  entryPoints: ["src/app.js"],
  bundle: true,
  minify: true,
  format: "iife",
  target: "es2019",
  outfile: "dist/dashboard.js",
  legalComments: "eof",
});

execFileSync("npx", ["@tailwindcss/cli", "-i", "src/app.css", "-o", "dist/tailwind.css", "--minify"], {
  stdio: "inherit",
});

const font = (pkg, file, family, extra = "") => {
  const b64 = readFileSync(`node_modules/@fontsource-variable/${pkg}/files/${file}`).toString("base64");
  return `@font-face{font-family:"${family}";font-style:normal;font-display:swap;font-weight:100 900;${extra}src:url(data:font/woff2;base64,${b64}) format("woff2-variations");}`;
};
const fonts = font("geist", "geist-latin-wght-normal.woff2", "Geist Variable");

writeFileSync("dist/dashboard.css", fonts + "\n" + readFileSync("dist/tailwind.css", "utf8"));
unlinkSync("dist/tailwind.css");
console.log("built dist/dashboard.js and dist/dashboard.css");
