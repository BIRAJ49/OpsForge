"""An in-memory stand-in for the GitHub endpoints that change proposals use."""

import base64
import hashlib
import json

import httpx

OWNER, NAME = "example", "shop"
URL = f"https://github.com/{OWNER}/{NAME}"


class GitHubRepository:
    def __init__(self, files):
        self.blobs, self.trees, self.commits, self.pulls = {}, {}, {}, {}
        self.requests = []
        self.on_commit = lambda: None
        # GitHub leaves out a part of the list when there are very many files.
        self.truncated = False
        self.branches = {"main": self.commit(files, [])}

    @staticmethod
    def _sha(*value):
        return hashlib.sha256(json.dumps(value).encode()).hexdigest()[:40]

    def commit(self, files, parents):
        sha = self._sha(sorted(files.items()), parents, len(self.commits))
        self.commits[sha] = {"tree": self._tree(files), "parents": parents}
        return sha

    def _tree(self, files):
        sha = self._sha("tree", sorted(files.items()))
        self.trees[sha] = dict(files)
        return sha

    def _blob(self, content):
        sha = self._sha("blob", content)
        self.blobs[sha] = content
        return sha

    def files(self, branch="main"):
        return self.trees[self.commits[self.branches[branch]]["tree"]]

    def push(self, files, branch="main"):
        head = self.branches[branch]
        self.branches[branch] = self.commit({**self.files(branch), **files}, [head])
        return self.branches[branch]

    def merge(self, number):
        pull = self.pulls[number]
        merged = self.push(self.files(pull["head"]))
        pull.update(state="closed", merged=True, merge_commit_sha=merged)
        return merged

    def _ancestors(self, sha):
        found, queue = set(), [sha]
        while queue:
            current = queue.pop()
            if current not in found:
                found.add(current)
                queue.extend(self.commits[current]["parents"])
        return found

    def _compare(self, base, head):
        if base in self._ancestors(head):
            return "ahead"
        return "behind" if head in self._ancestors(base) else "diverged"

    def _entries(self, sha, recursive):
        files = self.trees[sha]
        if recursive:
            return [self._file(path, content) for path, content in files.items()]
        directories = {path.split("/", 1)[0] for path in files if "/" in path}
        return [
            self._file(path, content)
            for path, content in files.items()
            if "/" not in path
        ] + [self._directory(files, name) for name in sorted(directories)]

    def _file(self, path, content):
        return {
            "path": path,
            "type": "blob",
            "mode": "100644",
            "sha": self._blob(content),
        }

    def _directory(self, files, name):
        nested = {
            path.removeprefix(f"{name}/"): content
            for path, content in files.items()
            if path.startswith(f"{name}/")
        }
        return {
            "path": name,
            "type": "tree",
            "mode": "040000",
            "sha": self._tree(nested),
        }

    def _read(self, kind, value, request):
        if kind == "ref":
            branch = value.removeprefix("heads/")
            return {"object": {"sha": self.branches[branch]}}
        if kind == "commits":
            return {"tree": {"sha": self.commits[value]["tree"]}}
        if kind == "trees":
            # The name of a commit works as well.
            tree = self.commits.get(value, {"tree": value})["tree"]
            entries = self._entries(tree, "recursive" in request.url.params)
            return {
                "tree": [] if self.truncated else entries,
                "truncated": self.truncated,
            }
        content = self.blobs[value].encode()
        return {
            "encoding": "base64",
            "size": len(content),
            "content": base64.encodebytes(content).decode(),
        }

    def _replace(self, files, item):
        if item["mode"] != "040000":
            files[item["path"]] = self.blobs[item["sha"]]
            return
        directory = f"{item['path']}/"
        for path in [name for name in files if name.startswith(directory)]:
            del files[path]
        for path, content in self.trees[item["sha"]].items():
            files[directory + path] = content

    def _write(self, kind, data):
        if kind == "blobs":
            return {"sha": self._blob(data["content"])}
        if kind == "trees":
            files = dict(self.trees[data["base_tree"]])
            for item in data["tree"]:
                self._replace(files, item)
            return {"sha": self._tree(files)}
        if kind == "commits":
            sha = self.commit(self.trees[data["tree"]], data["parents"])
            self.on_commit()
            return {"sha": sha}
        self.branches[data["ref"].removeprefix("refs/heads/")] = data["sha"]
        return {"ref": data["ref"]}

    def _content(self, path, request):
        files = self.trees[self.commits[request.url.params["ref"]]["tree"]]
        if path not in files:
            return httpx.Response(404)
        return httpx.Response(200, json=self._file(path, files[path]))

    def __call__(self, request):
        self.requests.append(request)
        assert request.headers["authorization"].startswith("Bearer ")
        path = request.url.path.removeprefix(f"/repos/{OWNER}/{NAME}/")
        data = json.loads(request.content or b"null")
        if path == request.url.path:
            return httpx.Response(200, json={"default_branch": "main"})
        if path == "pulls":
            number = len(self.pulls) + 1
            self.pulls[number] = {**data, "state": "open", "merged": False}
            return httpx.Response(201, json={"number": number})
        kind, _, value = path.partition("/")
        if kind == "pulls":
            return httpx.Response(200, json=self.pulls[int(value)])
        if kind == "compare":
            base, head = value.split("...")
            comparison = {
                "status": self._compare(base, head),
                "merge_base_commit": {"sha": base},
            }
            return httpx.Response(200, json=comparison)
        if kind == "contents":
            return self._content(value, request)
        kind, _, value = value.partition("/")
        if request.method == "PATCH":
            self.branches[value.removeprefix("heads/")] = data["sha"]
            return httpx.Response(200, json={})
        if kind == "ref" and value.removeprefix("heads/") not in self.branches:
            return httpx.Response(404)
        if request.method == "POST":
            return httpx.Response(201, json=self._write(kind, data))
        return httpx.Response(200, json=self._read(kind, value, request))
