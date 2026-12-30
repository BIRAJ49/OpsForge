---
title: Push generated files from OpsForge to GitHub
domain: opsforge
---
Connect your GitHub account in Settings, open the project and choose the push to GitHub. Pick an existing branch or create a new one, look at the files, then push. OpsForge never force-pushes.

If GitHub refuses the push, a branch rule may protect the branch: push to a new branch and open a pull request. If the repository cannot be found, check that the connected account may write to it, and that the organization allows the OpsForge app.

A GitHub Actions workflow is only included when you select it, or when your description asks for CI.
