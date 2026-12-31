from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    APP_NAME: str = "OpsForge"
    APP_ENV: str = "development"
    APP_DEBUG: bool = False
    API_PREFIX: str = "/api"
    # The header in which a proxy tells the visitor's address, such as CF-Connecting-IP.
    # Set it only when every request comes through that proxy.
    CLIENT_IP_HEADER: str = ""

    DATABASE_URL: str = Field(min_length=1)

    JWT_SECRET_KEY: str = "change-this-secret"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    CORS_ORIGINS: str = "http://localhost:5173"

    ADMIN_EMAIL: str = "birajadhikari49@gmail.com"
    ADMIN_PASSWORD: str = "change-this-admin-password"
    ADMIN_NAME: str = "Biraj Admin"

    EMAIL_PROVIDER: Literal["console", "smtp", "resend"] = "console"
    SMTP_HOST: str | None = None
    SMTP_PORT: int | None = None
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM_EMAIL: str = "birajadhikari49@gmail.com"
    RESEND_API_KEY: str | None = None

    GITHUB_CLIENT_MODE: str = "token"
    GITHUB_TOKEN: str | None = None
    GITHUB_USERNAME: str = "BIRAJ49"
    GITHUB_DEFAULT_BRANCH: str = "main"
    GITHUB_PROJECT_REPO_FORMAT: str = "opsforge-{project-name}"
    GITHUB_GITOPS_REPO: str = "opsforge-gitops"
    GITHUB_OAUTH_CLIENT_ID: str | None = None
    GITHUB_OAUTH_CLIENT_SECRET: str | None = None
    GITHUB_OAUTH_REDIRECT_URI: str = (
        "http://localhost:8000/api/integrations/github/oauth/callback"
    )
    FRONTEND_URL: str = "http://localhost:5173"

    GHCR_REGISTRY: str = "ghcr.io"
    GHCR_USERNAME: str = "biraj49"
    GHCR_TOKEN: str | None = None
    GHCR_IMAGE_FORMAT: str = "ghcr.io/biraj49/{project-name}:{tag}"

    KUBERNETES_MODE: str = "kubeconfig"
    KUBECONFIG_PATH: str | None = None
    KUBERNETES_CONTEXT: str = "opsforge-k3d"
    KUBERNETES_LOCAL_CLUSTER: str = "opsforge"
    KUBERNETES_DEFAULT_NAMESPACE: str = "opsforge"
    KUBERNETES_PRODUCTION_NAMESPACE: str = "opsforge-prod"
    KUBERNETES_PRODUCTION_TYPE: str = "k3s-ec2"
    # Enable only after the staging isolation gate and resource budget approval.
    PROJECT_NAMESPACE_PROVISIONING_ENABLED: bool = False
    GITOPS_ROLLBACK_ENABLED: bool = False
    PROJECT_INGRESS_NAMESPACE: str = "ingress-nginx"
    PROJECT_NAMESPACE_QUOTA: dict[str, str] = Field(default_factory=dict)
    PROJECT_CONTAINER_LIMITS: dict[str, dict[str, str]] = Field(default_factory=dict)

    ARGOCD_SERVER: str | None = None
    ARGOCD_TOKEN: str | None = None
    ARGOCD_USERNAME: str | None = None
    ARGOCD_PASSWORD: str | None = None
    ARGOCD_NAMESPACE: str = "argocd"
    ARGOCD_APP_FORMAT: str = "{project-name}-{environment}"
    ARGOCD_AUTO_SYNC: bool = True
    ARGOCD_PRUNE: bool = True
    ARGOCD_SELF_HEAL: bool = True
    # Argo CD AppProject for registered user apps. Set it only once that project exists.
    ARGOCD_TENANT_PROJECT: str = "default"

    AI_PROVIDER: str = "rule_based"
    AI_ENABLED: bool = False
    AI_REQUEST_TIMEOUT_SECONDS: int = 30
    AI_GENERATION_BUDGET_SECONDS: int = 40
    AI_GENERATION_CONCURRENCY: int = 4
    AI_MODEL_BASE_URL: str = "http://127.0.0.1:8081/v1"
    AI_MODEL_NAME: str = "opsforge-sft"
    AI_MODEL_API_KEY: str | None = None
    OPENROUTER_API_KEY: str | None = None
    OPENROUTER_MODEL: str = "openrouter/free"
    OPENROUTER_FALLBACK_MODELS: str = "meta-llama/llama-3.1-8b-instruct:free,mistralai/mistral-7b-instruct:free,google/gemma-2-9b-it:free"
    OPENROUTER_USE_FREE_FALLBACKS: bool = True
    OPENROUTER_MAX_MODEL_ATTEMPTS: int = 12
    # Independent chatbot configuration. No external provider fallback.
    CHATBOT_ENABLED: bool = False
    CHATBOT_KNOWLEDGE_ENABLED: bool = False
    CHATBOT_KNOWLEDGE_PATH: str = ""
    CHATBOT_MODEL_JSON_MODE: bool = True
    CHATBOT_MODEL_AUTH_REQUIRED: bool = False
    CHATBOT_MODEL_INPUT_BYTES: int = Field(default=32_000, ge=1_024, le=65_536)
    CHATBOT_MODEL_MAX_TOKENS: int = Field(default=800, ge=64, le=800)
    CHATBOT_RUNTIME_ENABLED: bool = False
    CHATBOT_RUNTIME_BUDGET_SECONDS: int = Field(default=10, ge=2, le=20)
    CHATBOT_MODEL_BASE_URL: str = ""
    CHATBOT_MODEL_NAME: str = ""
    CHATBOT_MODEL_API_KEY: str | None = None
    CHATBOT_REQUEST_TIMEOUT_SECONDS: int = Field(default=25, ge=1, le=60)
    PROJECT_ANALYZER_MODE: str = "rule_based"
    MAX_UPLOAD_SIZE_MB: int = 50
    MAX_UPLOAD_FILE_SIZE_MB: int = 100
    MAX_UPLOAD_FILE_COUNT: int = 10000
    MAX_UPLOAD_PATH_DEPTH: int = 32
    MAX_UPLOAD_PATH_LENGTH: int = 1024
    UPLOAD_TEMP_DIR: str = "/tmp/opsforge-uploads"
    DELETE_UPLOAD_AFTER_ANALYSIS: bool = True
    ALLOW_GITHUB_IMPORT: bool = True
    ALLOW_ZIP_UPLOAD: bool = True
    MONITORING_MODE: str = "mock"
    PROMETHEUS_URL: str = (
        "http://monitoring-kube-prometheus-prometheus.monitoring.svc.cluster.local:9090"
    )
    PROMETHEUS_QUERY_TIMEOUT_SECONDS: int = 12
    PROJECT_HTTP_METRICS_ENABLED: bool = False
    LOGS_MODE: str = "off"
    LOKI_URL: str = "http://loki.monitoring.svc.cluster.local:3100"
    LOKI_QUERY_TIMEOUT_SECONDS: int = 12
    LOKI_DEFAULT_NAMESPACE: str = "opsforge-system"

    INFRASTRUCTURE_AWS_ENABLED: bool = False

    TRIVY_ENABLED: bool = False
    TRIVY_PATH: str = "trivy"
    # Address of a separate scanner (app/scanner.py). Then nothing is scanned in here.
    SCANNER_URL: str = ""

    REDIS_URL: str = "redis://localhost:6379/0"

    @field_validator("CORS_ORIGINS")
    @classmethod
    def validate_cors(cls, value: str) -> str:
        return value or "http://localhost:5173"

    @field_validator("SMTP_PORT", mode="before")
    @classmethod
    def blank_int_to_none(cls, value):
        return None if value == "" else value

    @property
    def cors_origins_list(self) -> list[str]:
        return [
            origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()
        ]

    @model_validator(mode="after")
    def validate_production_secrets(self):
        strict_secret_envs = {"production", "staging"}
        if self.APP_ENV.lower() in strict_secret_envs:
            weak_values = {
                "JWT_SECRET_KEY": self.JWT_SECRET_KEY,
                "ADMIN_PASSWORD": self.ADMIN_PASSWORD,
            }
            for name, value in weak_values.items():
                if value.startswith("change-this") or len(value) < 16:
                    raise ValueError(
                        f"{name} must be set to a strong environment value in production"
                    )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
