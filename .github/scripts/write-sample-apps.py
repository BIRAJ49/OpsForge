#!/usr/bin/env python3
"""Write small apps together with the files OpsForge generates for them.

Usage: write-sample-apps.py <directory>
"""

import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / "backend"))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from app.models.project import DeploymentType, Environment, Project  # noqa: E402
from app.services.generate_from_analysis_service import (  # noqa: E402
    generate_from_analysis,
)
from app.services.project_analyzer_service import read_code, save_analysis  # noqa: E402

# The same versions as OpsForge itself, so they are kept up to date in one place.
PYTHON_PACKAGES = [
    line
    for line in (REPOSITORY / "backend/requirements.txt").read_text().splitlines()
    if line.startswith(("fastapi==", "uvicorn"))
]
FRONTEND = json.loads((REPOSITORY / "frontend/package.json").read_text())
VITE_VERSION = FRONTEND["devDependencies"]["vite"]
REACT_VERSION = FRONTEND["dependencies"]["react"]

SAMPLES = {
    "sample-python": {
        "requirements.txt": "\n".join(PYTHON_PACKAGES) + "\n",
        # Like many small apps, this one saves its data next to its code.
        "main.py": """import sqlite3

from fastapi import FastAPI

app = FastAPI()
database = sqlite3.connect("visits.db", check_same_thread=False)
database.execute("CREATE TABLE IF NOT EXISTS visits (id INTEGER PRIMARY KEY)")


@app.get("/")
def home():
    database.execute("INSERT INTO visits DEFAULT VALUES")
    return {"status": "running"}
""",
        "frontend/package.json": json.dumps(
            {
                "private": True,
                "scripts": {"build": "vite build"},
                "devDependencies": {"vite": VITE_VERSION},
            }
        ),
        "frontend/index.html": "<!doctype html>\n<title>Sample</title>\n<p>running</p>\n",
    },
    "sample-node": {
        "package.json": json.dumps(
            {
                "private": True,
                "scripts": {"start": "node server.js"},
                "dependencies": {"express": "^5.1.0"},
            }
        ),
        "server.js": """const express = require('express')

const app = express()
app.get('/', (request, response) => response.json({ status: 'running' }))
app.listen(3000)
""",
    },
    "sample-go": {
        "go.mod": "module sample\n\ngo 1.23\n",
        # A second program and a shared package, like in many Go repositories.
        "cmd/migrate/main.go": "package main\n\nfunc main() {}\n",
        "internal/text/text.go": 'package text\n\nconst Status = "running"\n',
        "cmd/api/main.go": """package main

import (
	"fmt"
	"log"
	"net/http"

	"sample/internal/text"
)

func main() {
	http.HandleFunc("/", func(response http.ResponseWriter, request *http.Request) {
		fmt.Fprint(response, text.Status)
	})
	log.Fatal(http.ListenAndServe(":8000", nil))
}
""",
    },
}

JAVA_SERVER = """import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;

public class Main {
    public static void main(String[] arguments) throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress(8080), 0);
        server.createContext("/", exchange -> {
            byte[] answer = "running".getBytes();
            exchange.sendResponseHeaders(200, answer.length);
            exchange.getResponseBody().write(answer);
            exchange.close();
        });
        server.start();
    }
}
"""
SAMPLES["sample-maven"] = {
    "backend/pom.xml": """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>sample</groupId>
  <artifactId>sample</artifactId>
  <version>1.0</version>
  <properties>
    <maven.compiler.release>17</maven.compiler.release>
    <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>
  </properties>
  <build>
    <plugins>
      <plugin>
        <artifactId>maven-jar-plugin</artifactId>
        <configuration>
          <archive><manifest><mainClass>Main</mainClass></manifest></archive>
        </configuration>
      </plugin>
    </plugins>
  </build>
</project>
""",
    "backend/src/main/java/Main.java": JAVA_SERVER,
}
# Without the wrapper, and with the app in a folder of its own, like `gradle init` does.
SAMPLES["sample-gradle"] = {
    "settings.gradle": "rootProject.name = 'sample'\ninclude 'app'\n",
    "build.gradle": "",
    "app/build.gradle": """plugins { id 'java' }
jar { manifest { attributes 'Main-Class': 'Main' } }
""",
    "app/src/main/java/Main.java": JAVA_SERVER,
}


# One page for every address, so it also answers after a reload.
SAMPLES["sample-next"] = {
    "package.json": json.dumps(
        {
            "private": True,
            "scripts": {"build": "next build", "start": "next start"},
            "dependencies": {
                "next": "^15.1.0",
                "react": REACT_VERSION,
                "react-dom": REACT_VERSION,
            },
        }
    ),
    "app/layout.js": """export default function Layout({ children }) {
  return <html lang="en"><body>{children}</body></html>
}
""",
    "app/[[...page]]/page.js": """export default function Page() {
  return <p>running</p>
}
""",
}
# Two apps in TypeScript that need a build: the backend on a port of its own, and Angular,
# which asks its own address for the data.
SAMPLES["sample-nest"] = {
    "package.json": json.dumps(
        {
            "private": True,
            "scripts": {
                "build": "nest build",
                "start": "nest start",
                "start:prod": "node dist/main",
            },
            "dependencies": {
                "@nestjs/common": "^11.0.0",
                "@nestjs/core": "^11.0.0",
                "@nestjs/platform-express": "^11.0.0",
                "reflect-metadata": "^0.2.2",
                "rxjs": "^7.8.1",
            },
            "devDependencies": {
                "@nestjs/cli": "^11.0.0",
                "@types/node": "^22.0.0",
                "typescript": "^5.7.3",
            },
        }
    ),
    "tsconfig.json": json.dumps(
        {
            "compilerOptions": {
                "emitDecoratorMetadata": True,
                "experimentalDecorators": True,
                "module": "commonjs",
                "outDir": "dist",
                "skipLibCheck": True,
                "target": "ES2022",
            },
            "include": ["src"],
        }
    ),
    "src/main.ts": """import { Controller, Get, Module } from '@nestjs/common'
import { NestFactory } from '@nestjs/core'

@Controller()
class Home {
  @Get(['', 'api'])
  status() {
    return { status: 'running' }
  }
}

@Module({ controllers: [Home] })
class App {}

NestFactory.create(App).then((app) => app.listen(process.env.PORT ?? 4000))
""",
    "frontend/package.json": json.dumps(
        {
            "private": True,
            "scripts": {"build": "ng build"},
            "dependencies": {
                "@angular/common": "^20.0.0",
                "@angular/compiler": "^20.0.0",
                "@angular/core": "^20.0.0",
                "@angular/platform-browser": "^20.0.0",
                "rxjs": "^7.8.1",
                "tslib": "^2.8.1",
            },
            "devDependencies": {
                "@angular/build": "^20.0.0",
                "@angular/cli": "^20.0.0",
                "@angular/compiler-cli": "^20.0.0",
                "typescript": "~5.8.3",
            },
        }
    ),
    "frontend/angular.json": json.dumps(
        {
            "version": 1,
            "projects": {
                "web": {
                    "projectType": "application",
                    "root": "",
                    "architect": {
                        "build": {
                            "builder": "@angular/build:application",
                            "options": {
                                "browser": "src/main.ts",
                                "index": "src/index.html",
                                "tsConfig": "tsconfig.json",
                            },
                        }
                    },
                }
            },
        }
    ),
    "frontend/proxy.conf.json": json.dumps(
        {"/api": {"target": "http://localhost:4000"}}
    ),
    "frontend/tsconfig.json": json.dumps(
        {
            "compilerOptions": {
                "module": "preserve",
                "moduleResolution": "bundler",
                "skipLibCheck": True,
                "strict": True,
                "target": "ES2022",
            },
            "files": ["src/main.ts"],
        }
    ),
    "frontend/src/index.html": """<!doctype html>
<html lang="en">
<head><title>running</title></head>
<body><app-root></app-root></body>
</html>
""",
    "frontend/src/main.ts": """import { Component, provideZonelessChangeDetection } from '@angular/core'
import { bootstrapApplication } from '@angular/platform-browser'

@Component({ selector: 'app-root', template: 'Sample' })
class App {}

bootstrapApplication(App, { providers: [provideZonelessChangeDetection()] })
""",
}

# Both apps use a package of the repository, which has to be built before they work.
SHARED = "@sample/text"
SAMPLES["sample-workspace"] = {
    "package.json": json.dumps(
        {"private": True, "workspaces": ["apps/*", "packages/*"]}
    ),
    "packages/text/package.json": json.dumps(
        {
            "name": SHARED,
            "version": "1.0.0",
            "type": "module",
            "main": "dist/index.js",
            "scripts": {"build": "mkdir -p dist && cp index.js dist"},
        }
    ),
    "packages/text/index.js": "export const text = 'running'\n",
    "apps/api/package.json": json.dumps(
        {
            "name": "api",
            "type": "module",
            "scripts": {"start": "node server.js"},
            "dependencies": {"express": "^5.1.0", SHARED: "*"},
        }
    ),
    "apps/api/server.js": f"""import express from 'express'
import {{ text }} from '{SHARED}'

const app = express()
app.get('/', (request, response) => response.json({{ status: text }}))
app.listen(3000)
""",
    "apps/web/package.json": json.dumps(
        {
            "name": "web",
            "type": "module",
            "scripts": {"build": "vite build"},
            "dependencies": {SHARED: "*"},
            "devDependencies": {"vite": VITE_VERSION},
        }
    ),
    "apps/web/index.html": """<!doctype html>
<title>Sample</title>
<p>running</p>
<script type="module" src="/main.js"></script>
""",
    "apps/web/main.js": f"import {{ text }} from '{SHARED}'\ndocument.title = text\n",
}


def write(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


def main() -> None:
    database = MagicMock()  # The files go to the directory; nothing is stored.
    for name, files in SAMPLES.items():
        root = Path(sys.argv[1]) / name
        write(root, files)
        project = Project(
            id=1,
            name=name,
            namespace=name,
            environment=Environment.dev,
            deployment_type=DeploymentType.kubernetes,
        )
        analysis = save_analysis(database, project.id, 1, read_code(root))
        generated = generate_from_analysis(database, project, analysis)
        write(root, {item.file_path: item.content for item in generated})


if __name__ == "__main__":
    main()
