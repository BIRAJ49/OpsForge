"""Name the parts of a repository that OpsForge has no template for."""

from pathlib import Path

from app.services.source_files import safe_read_text

NOTHING_FOUND = (
    "OpsForge did not find an app in this repository that it has a template for."
)
# Without a template in their own language, these apps cannot run in any generated image.
LANGUAGES = ("PHP", "Ruby", ".NET", "Rust", "Elixir")
FILE_LANGUAGES = {
    "composer.json": "PHP",
    "index.php": "PHP",
    "Cargo.toml": "Rust",
    "mix.exs": "Elixir",
}
SUFFIX_LANGUAGES = {".csproj": ".NET", ".fsproj": ".NET", ".sln": ".NET"}
# A Gemfile on its own can also belong to a mobile app or a documentation site.
RUBY_SERVERS = ("rails", "sinatra", "hanami", "puma")
# They use Vite or React too, but build something else than a folder of static files.
NODE_FRONTENDS = {
    "@sveltejs/kit": "SvelteKit",
    "nuxt": "Nuxt",
    "@remix-run/react": "Remix",
    "@react-router/dev": "React Router as a framework",
    "@tanstack/react-start": "TanStack Start",
    "astro": "Astro",
    "gatsby": "Gatsby",
    "react-native": "React Native",
}
NODE_SERVERS = {
    "fastify": "Fastify",
    "koa": "Koa",
    "hono": "Hono",
    "@hapi/hapi": "hapi",
}
PYTHON_APPS = {"streamlit": "Streamlit", "gradio": "Gradio"}
PLAIN_HTML = "plain HTML sites"
OTHER_NODE_APP = "this kind of Node.js app"
OTHER_PYTHON_APP = "this kind of Python app"


class NoTemplateError(ValueError):
    """Nothing can be generated for the project. The text is meant for its owner."""


def no_template_message(name: str) -> str:
    return f"OpsForge has no template for {name} yet."


def language_of(path: Path) -> str | None:
    if path.name == "Gemfile":
        text = safe_read_text(path).lower()
        return "Ruby" if any(name in text for name in RUBY_SERVERS) else None
    return FILE_LANGUAGES.get(path.name) or SUFFIX_LANGUAGES.get(path.suffix)


def languages_by_folder(files: list[Path]) -> dict[Path, str]:
    """The folders of apps in a language without a template, the outermost first."""
    found: dict[Path, str] = {}
    for path in sorted(files, key=lambda path: (len(path.parts), path)):
        language = language_of(path)
        if language:
            found.setdefault(path.parent, language)
    return found


def first_named(names: dict[str, str], dependencies: dict) -> str | None:
    return next((label for name, label in names.items() if name in dependencies), None)
