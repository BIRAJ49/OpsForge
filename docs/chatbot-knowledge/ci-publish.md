---
title: GitHub Actions cannot build or publish the image
domain: ci
---
Open the failed run in the Actions tab of the repository and read the first error, not the last one.

- `permission_denied: write_package` or 403 while pushing to GHCR: the workflow needs `packages: write`. If the package was first published from somewhere else, give the repository access to it in the package settings.
- `npm ci` fails: `package-lock.json` is missing or does not match `package.json`. Run `npm install` and commit the lock file.
- The deploy job cannot push its commit: a branch rule blocks it. Allow the workflow, or deploy through a pull request.

The workflow runs in your own repository. OpsForge does not run it.
