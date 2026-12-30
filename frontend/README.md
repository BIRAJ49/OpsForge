# OpsForge frontend

React 19 SPA built with Vite and Tailwind CSS. Pages consume the FastAPI API via
Axios. React Router separates public, user-only and admin routes; route guards
improve navigation but do not replace backend authorization.

## Setup

Use Node.js 22 and npm (matching the Dockerfile and application CI). Run the API
locally on port 8000 using [backend instructions](../backend/README.md).

```bash
cd frontend
npm ci
test -f .env || cp .env.example .env
npm run dev
```

Open http://localhost:5173. `VITE_API_URL=http://localhost:8000/api` points the
development build at the local API. Set the backend CORS origin to
`http://localhost:5173`. No secrets belong in a `VITE_*` variable: values are
embedded in the browser bundle.

The production image builds with `VITE_API_URL=/api`, serves on port 8080 using
Nginx and proxies the API internally. In root Compose, open the configured
`OPSFORGE_HTTP_PORT` (80 by default); the API does not publish a separate host port.

## Project structure

- `src/App.jsx`: routing, authentication, workspace guards and layout.
- `src/pages/saas/` and `src/pages/admin/`: public, user and admin views.
- `src/components/layout/`, `src/components/ui/`: shared layout and components.
- `src/services/api.js`: API base URL, bearer token and renewing a login that ran out.
- `src/index.css`, `src/config/`, `src/utils/`: styling, route configuration,
  local generation and helpers.
- `nginx.conf`: allowlist of the routes in `src/App.jsx` (a test compares both), API
  proxy, browser caching, 50 MiB request limit, browser security headers and frontend
  health endpoint.

## Main user journeys

- `/`, `/generate`, `/result/:id`: public landing, generator and result.
  Guest output is browser-local; the API tracks a three-generation usage limit.
- `/login`, `/signup`, `/forgot-password`, `/reset-password`: authentication.
- `/dashboard`, `/app/overview`, `/app/projects`, `/app/upload-project`,
  `/app/projects/:projectId/analysis`: signed-in user workspace.
- `/app/projects/:projectId/github/push`, `/app/generated-files/:fileId`: review,
  publish and retrieve generated output.
- `/app/deployments`, `/app/gitops`, `/app/kubernetes`, `/app/monitoring`,
  `/app/logs`, `/app/incidents`, `/app/healing-actions`, `/app/security`:
  operational pages. When their data cannot be loaded, they say so instead of
  showing sample rows.
- `/admin/dashboard`, `/admin/user-management`, `/admin/generated-projects`,
  `/admin/system-usage`, `/admin/audit-logs`: admin workspace.

Use `App.jsx` as the route source of truth. When adding a route, update the
Nginx SPA allowlist as well as navigation and test a direct refresh in the built
container. **Known gap:** the current Nginx allowlist does not include the
project-specific GitHub push path even though React Router does.

## UI responsibilities

Retain the established landing-page theme and layout; refine other surfaces
using shared tokens and accessible components. Dashboards use real response data
where available, with explicit empty/loading/error states. Recharts
charts preserve numeric series. Framer Motion and Lenis should respect reduced
motion and accessibility; optional React Three Fiber is an on-demand status
view with a 2D fallback. Keep keyboard focus visible and test mobile widths,
long filenames, authentication links and table overflow.

## Checks

```bash
npm run lint
npm run test
npm run test:coverage
npm run build
npm run audit:ci
```

`npm run preview` serves the built bundle locally. It is not a production
server. Audit scripts may require network access. CI builds the same locked
dependencies (`npm ci`); do not regenerate the lockfile merely to run a check.
See [release procedure](../docs/release-process.md) for the full CI gate.
