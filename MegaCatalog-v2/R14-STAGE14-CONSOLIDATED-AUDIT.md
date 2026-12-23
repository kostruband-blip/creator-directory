# R14-STAGE14-CONSOLIDATED-AUDIT

**Date:** 2026-12-19
**Repository:** C:\MegaCatalog-v2
**R14-14-CLOSEOUT:** ACCEPTED (unchanged)
**Stage 14:** OPEN

## 1. Windows Volume and NTFS Identity (measured)
- Drive C: DRIVE_FIXED, NTFS, max component length 255
- Volume Serial Number: 0x8cf50d77
- File ID C:\: 0x00000000000000000005000000000005
- File ID C:\MegaCatalog-v2: 0x0000000000000000002c00000007c4d7

## 2. Stage 14 Modules Added
- src/lib/stage14-release-id.mjs (R14-B07)
- src/lib/stage14-path-matrix.mjs (R14-B01)
- src/lib/stage14-path-families.mjs (R14-B02)
- src/lib/stage14-os-preflight.mjs (R14-B03, R14-B04, R14-B05)
- src/lib/stage14-report-and-html.mjs (R14-B12, R14-B13, R14-B15)

## 3. Latest Test Run Evidence
- Command: node --test tests/r14-b03-b04-b05.test.mjs tests/r14-b02.test.mjs tests/r14-b01.test.mjs tests/r14-b12-b13-b15.test.mjs tests/r14-b06-b07.test.mjs tests/deliver-release.test.mjs
- Result: tests 48, suites 0, pass 48, fail 0, cancelled 0, skipped 0, todo 0, duration_ms 585.6806

## 4. Blocker Statuses
- CLOSED: R14-B06, R14-B07
- OPEN (modules + unit tests passing; environment evidence & Architect sign-off pending): R14-B01, R14-B02, R14-B03, R14-B04, R14-B05, R14-B12, R14-B13, R14-B15
- OPEN (Next.js 15.5.0 audit, allowlist approval & logsRoot/reportsRoot checks pending): R14-B08, R14-B09, R14-B10, R14-B11, R14-B14

## 5. Isolated Offline Audit next@15.5.0 (2026-12-19)
- Workspace: C:\MegaCatalog-v2-build\audit-next1550 (zero symlinks/junctions, zero writes to source node_modules)
- Resolution: NODE_PATH + isolated tsconfig paths (next, next/*, react, react/*) -> EXIT_CODE=0
- Minimal allowlist (6 files): package.json, tsconfig.json, next.config.mjs, next-env.d.ts, src/app/layout.tsx, src/app/page.tsx
- Exported out/ file count: 19 (out/404.html, out/index.html, out/index.txt, 2 manifests, 14 chunks)
- Logs/Reports NTFS File IDs: C:\build-logs = 0x000000000000000000270000000a9438, C:\build-reports = 0x000000000000000000380000000a943f
- .next top-level entries:
  - DIR cache
  - DIR diagnostics
  - DIR server
  - DIR static
  - DIR types
  - FILE app-build-manifest.json
  - FILE app-path-routes-manifest.json
  - FILE BUILD_ID
  - FILE build-manifest.json
  - FILE export-detail.json
  - FILE export-marker.json
  - FILE images-manifest.json
  - FILE next-minimal-server.js.nft.json
  - FILE next-server.js.nft.json
  - FILE package.json
  - FILE prerender-manifest.json
  - FILE react-loadable-manifest.json
  - FILE required-server-files.json
  - FILE routes-manifest.json
  - FILE trace
