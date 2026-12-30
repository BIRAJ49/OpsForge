---
title: Environment variable or secret is missing
domain: kubernetes
---
Settings that are not secret belong in the ConfigMap, and passwords and keys in a Secret. The generated guide in README.md lists the variables that OpsForge found in the code.

`CreateContainerConfigError` means that a Secret or ConfigMap, or a key in it, does not exist in the namespace. Compare the names with `kubectl get secret,configmap -n <namespace>`.

Pods read environment variables only when they start. After a change, run `kubectl rollout restart deployment/<name> -n <namespace>`. Never commit secret values to Git, and never paste them into a chat.
