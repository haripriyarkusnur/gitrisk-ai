// Runs after the Netlify build. Netlify cannot read environment variables in redirect rules, so write them here.
import { writeFileSync } from "node:fs";

const backend = (process.env.BACKEND_URL ?? "").trim().replace(/\/+$/, "");
if (!/^https:\/\/[a-z0-9.-]+$/i.test(backend)) {
  console.error("Set BACKEND_URL in Netlify to the backend's address, for example https://gitrisk-api.onrender.com");
  process.exit(1);
}
writeFileSync("dist/_redirects", `/api/*  ${backend}/api/:splat  200!\n/*  /index.html  200\n`);
console.log(`API requests go to ${backend}`);
