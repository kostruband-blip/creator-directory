import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import {
  adaptDatasetToSiteItems,
  buildStaticSiteInMemory,
  buildInMemoryArtifactBundle,
} from "../src/lib/stage14-site-generator.mjs";
import { validateWindowsSegments } from "../src/lib/stage14-path-matrix.mjs";
import { sortPathsUtf8 } from "../src/lib/stage14-report-and-html.mjs";
import { materializeVerifiedReleaseInput } from "./deliver-release.mjs";
import { buildStaticSiteFromExportDir } from "../src/lib/release-to-site.mjs";

export function buildAndWriteStaticSite({ origin, dataset, outDir }) {
  if (typeof outDir !== "string" || outDir.length === 0) {
    throw new TypeError("outDir must be a non-empty string");
  }
  const items = adaptDatasetToSiteItems(dataset);
  const site = buildStaticSiteInMemory({ origin, items });
  const bundle = buildInMemoryArtifactBundle(origin, site);

  const resolvedOut = path.resolve(outDir);
  if (fs.existsSync(resolvedOut)) {
    const existing = fs.readdirSync(resolvedOut);
    if (existing.length > 0) {
      throw new Error("Output directory must be empty: " + resolvedOut);
    }
  } else {
    fs.mkdirSync(resolvedOut, { recursive: true });
  }

  const written = [];
  for (const relPath of sortPathsUtf8(Array.from(bundle.keys()))) {
    const segments = relPath.split("/");
    if (!validateWindowsSegments(segments)) {
      throw new Error("Invalid output path segment: " + relPath);
    }
    const target = path.join(resolvedOut, ...segments);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    const bytes = bundle.get(relPath);
    fs.writeFileSync(target, bytes, { flag: "wx" });
    written.push({ path: relPath, byteLength: bytes.byteLength });
  }

  return {
    outDir: resolvedOut,
    locales: site.locales.slice(),
    pageCount: site.pages.length,
    fileCount: written.length,
    files: written,
  };
}

export function buildStaticSiteFromVerifiedRelease({
  verifiedToken,
  inputFilePath,
  expectedRunDirId,
  origin,
  outDir,
  materializeFn = materializeVerifiedReleaseInput,
}) {
  if (typeof materializeFn !== "function") {
    throw new TypeError("materializeFn must be a function");
  }
  if (typeof inputFilePath !== "string" || inputFilePath.length === 0) {
    throw new TypeError("inputFilePath must be a non-empty string");
  }
  const materialized = materializeFn(verifiedToken, inputFilePath, expectedRunDirId);
  const resolvedInput = path.resolve(inputFilePath);
  const raw = fs.readFileSync(resolvedInput, "utf8");
  const dataset = JSON.parse(raw);
  const summary = buildAndWriteStaticSite({ origin, dataset, outDir });
  return {
    ...summary,
    materialized: materialized ?? null,
  };
}

export function parseCliArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i += 2) {
    const key = argv[i];
    const val = argv[i + 1];
    if (!key || !key.startsWith("--") || typeof val !== "string") {
      throw new Error(
        "Usage: node scripts/build-static-site.mjs (--input <dataset.json> | --export-dir <dir>) --origin <https://host> --out <dir>"
      );
    }
    args[key.slice(2)] = val;
  }
  const hasInput = typeof args.input === "string" && args.input.length > 0;
  const hasExportDir = typeof args["export-dir"] === "string" && args["export-dir"].length > 0;
  if (hasInput === hasExportDir) {
    throw new Error("Specify exactly one of --input or --export-dir");
  }
  if (!args.origin || !args.out) {
    throw new Error("Required flags: --origin, --out");
  }
  return {
    input: hasInput ? args.input : null,
    exportDir: hasExportDir ? args["export-dir"] : null,
    origin: args.origin,
    out: args.out,
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const { input, exportDir, origin, out } = parseCliArgs(process.argv.slice(2));
  const summary = exportDir
    ? buildStaticSiteFromExportDir({ exportDir, origin, outDir: out })
    : buildAndWriteStaticSite({
        origin,
        dataset: JSON.parse(fs.readFileSync(path.resolve(input), "utf8")),
        outDir: out,
      });
  process.stdout.write(JSON.stringify(summary, null, 2) + "\n");
}
