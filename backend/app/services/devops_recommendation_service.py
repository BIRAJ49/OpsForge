from app.services.node_app_service import NEXT_BUILD_FOLDER

STRATEGIES = {
    "fullstack": "Kubernetes GitOps using Argo CD with GHCR images",
    "frontend": "Dockerized static frontend with GitHub Actions and Kubernetes ingress",
    "backend": "Dockerized API service with Kubernetes deployment, probes, secrets, and CI security checks",
}
UNKNOWN_STRATEGY = "Start with Docker Compose, then add Kubernetes and GitOps once the runtime is confirmed"
NEXT_STRATEGY = (
    "Dockerized Next.js server with Kubernetes deployment, probes and ingress"
)
NEXT_STEPS = [
    "Review masked environment variables and create secure secret values",
    "Generate DevOps files from the analysis",
    "Preview generated files before pushing to GitHub",
    "If needed, generate a workflow for your repository; GitHub Actions runs it after you push the file, not during upload",
]


def _strategy(analysis: dict) -> str:
    project_type = analysis.get("detected_project_type")
    runtime = analysis.get("frontend_runtime") or {}
    if project_type == "frontend" and runtime.get("output_dir") == NEXT_BUILD_FOLDER:
        return NEXT_STRATEGY
    return STRATEGIES.get(project_type, UNKNOWN_STRATEGY)


def build_recommendations(analysis: dict) -> dict:
    missing = analysis.get("missing_devops_files") or []
    unknown = analysis.get("detected_project_type") == "unknown"
    nothing_to_generate = unknown and bool(analysis.get("without_template"))
    warnings = []
    if "Dockerfile" in missing:
        warnings.append("No Dockerfile found")
    if "Kubernetes manifests" in missing:
        warnings.append("No Kubernetes resource limits or probes found")
    if unknown and not nothing_to_generate:
        warnings.append(
            "Project type could not be detected; review the project profile before generating files"
        )
    for env_file in analysis.get("committed_env_files") or []:
        warnings.append(f"Environment file committed to the repository: {env_file}")

    # Workflow presence is inventory, not evidence that a project needs GitHub Actions.
    recommended = [item for item in missing if item != "GitHub Actions workflow"]
    risk = 25 + min(len(recommended) * 6, 45) + min(len(warnings) * 8, 30)
    return {
        "recommended_files": recommended,
        "recommended_deployment_strategy": None
        if nothing_to_generate
        else _strategy(analysis),
        "risk_score": min(risk, 100),
        "security_warnings": sorted(
            {*analysis.get("security_warnings", []), *warnings}
        ),
        "recommended_next_steps": [] if nothing_to_generate else list(NEXT_STEPS),
    }
