---
title: Docker image does not build
domain: docker
---
Read the first failing step of the build.

- `COPY failed` or `not found`: the file is not in the build folder, or `.dockerignore` leaves it out. Paths start at the folder that is given to `docker build`, not at the Dockerfile.
- A Python package does not install: it has no ready-made build for this Python version. Pin a version that has one, or install a compiler in the build stage.
- `exec format error` when starting: the image was built for another processor. Build with `--platform linux/amd64` for an ordinary cloud server.
- `no space left on device`: remove unused images with `docker image prune`.
