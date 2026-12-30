---
title: Create a project in OpsForge from code or a description
domain: opsforge
---
There are two ways to start:

- **Upload repository:** upload a ZIP of up to 50 MB or import a GitHub repository. OpsForge reads the code to find the framework, database and ports, without running it. Then you choose the files it writes.
- **Generate project:** describe the app in your own words or start from a template. Name the framework and the database, or the files assume FastAPI. OpsForge writes the deployment files, not the app itself.

OpsForge has templates for FastAPI, Django, Flask, Express, NestJS, Go and Java backends, and for React, Vue, Angular and Next.js frontends. For private repositories, connect GitHub in Settings first.
