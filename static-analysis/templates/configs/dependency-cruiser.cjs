/**
 * Analyze-only dependency-cruiser boundary template for Next.js App Router portals.
 * Copy to repository root as `.dependency-cruiser.cjs`.
 * Target baseline: `shipyard-kit/portal`.
 *
 * Run (read-only JSON report):
 *   npx depcruise src --config .dependency-cruiser.cjs --output-type json > depcruise.json
 *
 * Notes on SSR / BFF boundary isolation:
 * - React client/presentational components (`src/components/**`) MUST NOT import server-only
 *   modules (`src/server/**`), Node built-ins, or database/SDK clients.
 * - Server-only helpers under `src/server/**` should add `import "server-only";` where
 *   bundled by Next.js App Router; pair this rule with `scripts/ssr-bff-boundaries.test.mjs`.
 * - Avoid importing `src/app/api/**` route handlers from UI components or shared libraries.
 * - Keep Zustand stores scoped under `src/state/**` or `src/app/store/**`.
 *   Baseline note: existing stores in `src/components/theme/store.ts`,
 *   `src/i18n/LanguageProvider.tsx`, and `src/lib/userStore.ts` are tracked as `warn`
 *   so Phase 2 refactors can converge incrementally without breaking existing builds.
 */

/** @type {import('dependency-cruiser').IConfiguration} */
module.exports = {
  forbidden: [
    {
      name: "no-circular",
      severity: "warn",
      comment:
        "Disallows circular module dependencies. Track existing cycles in weekly reports and burn down before upgrading to error.",
      from: {},
      to: {
        circular: true,
      },
    },
    {
      name: "no-components-to-server",
      severity: "error",
      comment:
        "Client/UI components under src/components must not import server-only code from src/server (prevents SSR/client bundle leaks).",
      from: {
        path: "^src/components/",
      },
      to: {
        path: "^src/server/",
      },
    },
    {
      name: "no-ui-to-api-routes",
      severity: "warn",
      comment:
        "UI components and client state should call HTTP/BFF endpoints via typed clients, not import App Router route handlers directly.",
      from: {
        path: "^src/(components|state|app/store)/",
      },
      to: {
        path: "^src/app/api/",
      },
    },
    {
      name: "zustand-store-scope",
      severity: "warn",
      comment:
        "Scope Zustand stores (`zustand`) to src/state or src/app/store. Existing legacy store locations are reported as tech debt for staged migration.",
      from: {
        path: "^src/",
        pathNot: [
          "^src/state/",
          "^src/app/store/",
          "\\.(test|spec)\\.(ts|tsx|js|jsx)$",
        ],
      },
      to: {
        path: "(^|/)node_modules/zustand(/|$)",
      },
    },
    {
      name: "no-state-to-server",
      severity: "error",
      comment:
        "Client state stores must never import server-only modules or Node built-ins.",
      from: {
        path: "^src/(state|app/store)/",
      },
      to: {
        path: "^src/server/",
      },
    },
    {
      name: "no-orphans-informational",
      severity: "info",
      comment:
        "Informational check for modules with no incoming or outgoing dependencies (complements Knip; Next.js App Router entry files are excluded).",
      from: {
        orphan: true,
        path: "^src/",
        pathNot: [
          "(^|/)\\.[^/]+\\.(js|cjs|mjs|ts|tsx)$",
          "\\.d\\.ts$",
          "\\.(test|spec)\\.(ts|tsx|js|jsx)$",
          "^src/app/.*(page|layout|loading|error|not-found|route|template|default|robots|sitemap|opengraph-image)\\.(ts|tsx)$",
          "^src/middleware\\.ts$",
        ],
      },
      to: {},
    },
  ],
  options: {
    doNotFollow: {
      path: [
        "node_modules",
        "\\.next",
        "\\.open-next",
        "\\.contentlayer",
        "static-dashboard/out",
      ],
    },
    exclude: {
      path: [
        "^public/",
        "^static-dashboard/out/",
        "^docs/",
        "\\.(generated|d)\\.(ts|tsx|js)$",
      ],
    },
    tsPreCompilationDeps: true,
    tsConfig: {
      fileName: "tsconfig.json",
    },
    enhancedResolveOptions: {
      exportsFields: ["exports"],
      conditionNames: ["import", "require", "node", "default", "types"],
      mainFields: ["module", "main", "types", "typings"],
    },
    reporterOptions: {
      text: {
        highlightFocused: true,
      },
    },
  },
};
