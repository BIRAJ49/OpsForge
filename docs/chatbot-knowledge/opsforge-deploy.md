---
title: Deploy a project with OpsForge and Argo CD
domain: opsforge
---
1. Push the generated Kubernetes files to the GitHub repository of the project.
2. Build and publish the images, for example with the generated GitHub Actions workflow. The cluster has to be able to read them.
3. Register the project on the GitOps page. Argo CD then keeps the cluster in line with the `k8s/` folder.

To change the image or the number of replicas, propose the change on the Deployments page. It opens a pull request, and Argo CD deploys it after you merge it. A finished sync does not prove that the app works, so check the Monitoring page afterwards.
