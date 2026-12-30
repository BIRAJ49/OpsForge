---
title: Pod restarts again and again (CrashLoopBackOff)
domain: kubernetes
---
CrashLoopBackOff means that the container starts, exits and is started again. It does not name the cause.

1. Read the log of the previous container: `kubectl logs <pod> --previous -n <namespace>`.
2. Look at the last state and exit code: `kubectl describe pod <pod> -n <namespace>`.

Exit code 1 is usually an error in the app, such as a missing environment variable or a database it cannot reach. Exit code 137 with the reason OOMKilled means too little memory. Exit code 127 means that the start command does not exist in the image. Exit code 0 means that the app ended by itself, although it should keep running.

Fix the cause in Git. A restart alone does not help.
