def build_recommendations(analysis: dict) -> dict:
    missing = analysis.get("missing_devops_files") or []
    warnings = []
    if "Dockerfile" in missing:
        warnings.append("No Dockerfile found")
    if "Kubernetes manifests" in missing:
        warnings.append("No Kubernetes resource limits or probes found")
    if analysis.get("detected_project_type") == "unknown":
        warnings.append(
            "Project type could not be detected; review the project profile before generating files"
        )
    for env_file in analysis.get("committed_env_files") or []:
        warnings.append(f"Environment file committed to the repository: {env_file}")

    if analysis.get("detected_project_type") == "fullstack":
        strategy = "Kubernetes GitOps using Argo CD with GHCR images"
    elif analysis.get("detected_project_type") == "frontend":
        strategy = (
            "Dockerized static frontend with GitHub Actions and Kubernetes ingress"
        )
    elif analysis.get("detected_project_type") == "backend":
        strategy = "Dockerized API service with Kubernetes deployment, probes, secrets, and CI security checks"
    else:
        strategy = "Start with Docker Compose, then add Kubernetes and GitOps once the runtime is confirmed"

    # Workflow presence is inventory, not evidence that a project needs GitHub Actions.
    recommended = [item for item in missing if item != "GitHub Actions workflow"]
    risk = 25 + min(len(recommended) * 6, 45) + min(len(warnings) * 8, 30)
    return {
        "recommended_files": recommended,
        "recommended_deployment_strategy": strategy,
        "risk_score": min(risk, 100),
        "security_warnings": sorted(
            {*analysis.get("security_warnings", []), *warnings}
        ),
        "recommended_next_steps": [
            "Review masked environment variables and create secure secret values",
            "Generate DevOps files from the analysis",
            "Preview generated files before pushing to GitHub",
            "If needed, generate a workflow for your repository; GitHub Actions runs it after you push the file, not during upload",
        ],
    }
