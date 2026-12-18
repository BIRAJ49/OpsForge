import yaml

from app.models.project import Environment, Project
from app.models.project_analysis import ProjectAnalysis
from app.services.generate_from_analysis_service import build_analysis_files

REPO = "https://github.com/organization/shop"


def _files() -> dict[str, str]:
    project = Project(name="shop", environment=Environment.dev, github_repo_url=REPO)
    analysis = ProjectAnalysis(
        detected_stack=["FastAPI"],
        backend_path=".",
        security_warnings=[],
        analysis_json={"project_profile": {"backend": {"enabled": True, "root": "."}}},
    )
    return {
        spec["file_path"]: spec["content"]
        for spec in build_analysis_files(project, analysis, {}, "Organization")
    }


def test_argo_cd_application_is_confined_to_its_own_project():
    files = _files()
    project, application = yaml.safe_load_all(files["argocd/application.yaml"])
    assert project["kind"] == "AppProject"
    assert application["spec"]["project"] == project["metadata"]["name"] == "shop-dev"
    spec = project["spec"]
    assert spec["sourceRepos"] == [application["spec"]["source"]["repoURL"]]
    assert spec["destinations"] == [application["spec"]["destination"]]
    assert spec["clusterResourceWhitelist"] == []
    allowed = {
        (item["group"], item["kind"]) for item in spec["namespaceResourceWhitelist"]
    }
    assert ("rbac.authorization.k8s.io", "RoleBinding") not in allowed
    # Every resource Argo CD syncs from k8s/ must be allowed by the project.
    source = application["spec"]["source"]
    assert source["directory"]["exclude"] == "namespace.yaml"
    for path, content in files.items():
        if not path.startswith("k8s/") or path.endswith(source["directory"]["exclude"]):
            continue
        for document in yaml.safe_load_all(content):
            group = document["apiVersion"].rpartition("/")[0]
            assert (group, document["kind"]) in allowed, (path, document["kind"])
            assert (
                document["metadata"]["namespace"]
                == spec["destinations"][0]["namespace"]
            )
