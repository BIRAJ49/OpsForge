---
title: Container is killed for using too much memory (OOMKilled)
domain: kubernetes
---
OOMKilled, with exit code 137, means that the container went over its memory limit.

Compare the highest memory use on the Monitoring page with the limit in the deployment file. If the use grows until the pod is killed, the app probably has a memory leak or loads too much at once. If it is steady just below the limit, raise the limit in Git.

For Java, the heap has to be smaller than the limit. For Node.js, `--max-old-space-size` sets the heap. More worker processes of Gunicorn or Uvicorn need more memory each.
