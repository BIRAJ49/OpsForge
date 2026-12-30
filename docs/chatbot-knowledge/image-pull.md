---
title: Image cannot be pulled (ImagePullBackOff, ErrImagePull)
domain: kubernetes
---
The cluster could not download the container image. `kubectl describe pod <pod> -n <namespace>` shows the exact message.

- `not found` or `manifest unknown`: the tag was never published, or the name is misspelled. Check that the GitHub Actions run which builds the image was successful.
- `denied` or `unauthorized`: the package is private. Packages on GHCR start as private. Make the package public in its GitHub settings, or give the namespace an image pull secret.
- `invalid reference format`: image names must be in lower case.
