---
title: Permission denied, because the container does not run as root
domain: docker
---
Containers from the files that OpsForge generates run as an ordinary user, not as root. `Permission denied` or `Read-only file system` means that the app writes to a place which that user may not write to, or that it opens a port below 1024.

Write temporary files to `/tmp`. Keep uploads and data in a volume, in a database or in object storage, because files in the container are lost on every restart. Use a port such as 8000 or 8080. In your own Dockerfile, use `COPY --chown=app:app` for files that the app changes.
