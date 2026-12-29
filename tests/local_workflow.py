"""Run a job of assignment3.yml locally, so the workflow can be tested without
pushing. It covers only what our workflow uses: `run` steps, `if`,
`continue-on-error`, GITHUB_ENV, and the checkout/artifact/setup-python actions.
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

from conftest import ROOT

WORKFLOW = ROOT / ".github/workflows/assignment3.yml"


def base_env():
    # The steps call plain `pytest` and `pip`; use the ones of this virtualenv
    env = {k: v for k, v in os.environ.items() if k != "API_NINJAS_KEY"}
    env["PATH"] = f"{Path(sys.executable).parent}:{env['PATH']}"
    return env


def secrets():
    line = next(l for l in (ROOT / ".env").read_text().splitlines()
                if l.startswith("API_NINJAS_KEY="))
    return {"API_NINJAS_KEY": line.split("=", 1)[1].strip().strip("\"'")}


def copy(src, dest):
    """Copy a file, but hard-link image archives: they would fill up /tmp."""
    if Path(src).stat().st_size > 10_000_000:
        os.link(src, dest)
    else:
        shutil.copy(src, dest)


def load():
    return yaml.safe_load(WORKFLOW.read_text())


class JobRunner:
    """One fresh runner machine: `workspace` is its disk, `artifacts` is shared."""

    def __init__(self, job, workspace, artifacts, base_env, secrets=None, on_checkout=None):
        self.workflow = load()
        self.job = self.workflow["jobs"][job]
        self.ws, self.artifacts = workspace, artifacts
        self.base_env, self.secrets = base_env, secrets or {}
        self.on_checkout = on_checkout      # lets a test break files after checkout
        self.env, self.outcomes, self.output, self.failed = {}, {}, "", False
        self.ws.mkdir(parents=True, exist_ok=True)
        self.artifacts.mkdir(parents=True, exist_ok=True)

    def run(self):
        self._load_env(self.workflow.get("env"))
        self._load_env(self.job.get("env"))
        for step in self.job["steps"]:
            if not self._condition(step.get("if")):
                continue
            ok = self._action(step) if "uses" in step else self._script(step)
            if "id" in step:
                self.outcomes[step["id"]] = "success" if ok else "failure"
            if not ok and not step.get("continue-on-error"):
                self.failed = True
        return self

    # --- expressions ---

    def _expand(self, value):
        def repl(m):
            scope, name = m.group(1).split(".", 1)
            return str({"secrets": self.secrets, "env": self.env}[scope].get(name, ""))
        return re.sub(r"\$\{\{\s*([\w.]+)\s*\}\}", repl, str(value))

    def _load_env(self, env):
        self.env.update({k: self._expand(v) for k, v in (env or {}).items()})

    def _condition(self, expr):
        if expr is None:
            return not self.failed
        expr = re.sub(r"^\s*\$\{\{|\}\}\s*$", "", str(expr))
        implicit = not re.search(r"\b(always|failure|success)\(\)", expr)
        expr = expr.replace("&&", " and ").replace("||", " or ")
        expr = re.sub(r"steps\.([\w-]+)\.outcome",
                      lambda m: repr(self.outcomes.get(m.group(1), "skipped")), expr)
        value = eval(expr, {"always": lambda: True, "failure": lambda: self.failed,
                            "success": lambda: not self.failed})
        return bool(value) and not (implicit and self.failed)

    # --- steps ---

    def _script(self, step):
        env_file = self.ws.parent / f"{self.ws.name}.env"
        env_file.write_text("")
        script = self.ws.parent / f"{self.ws.name}.sh"
        script.write_text(self._expand(step["run"]))
        flags = ["-eo", "pipefail"] if step.get("shell") == "bash" else ["-e"]
        cmd = ["bash", *flags, str(script)]
        if subprocess.run(["docker", "info"], capture_output=True).returncode and shutil.which("sg"):
            cmd = ["sg", "docker", "-c", shlex.join(cmd)]
        env = {**self.base_env, **self.env, "GITHUB_ENV": str(env_file),
               **{k: self._expand(v) for k, v in step.get("env", {}).items()}}
        res = subprocess.run(cmd, cwd=self.ws, env=env, text=True, timeout=900,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.output += res.stdout
        for line in env_file.read_text().splitlines():
            key, _, value = line.partition("=")
            self.env[key] = value
        return res.returncode == 0

    def _action(self, step):
        name = step["uses"].split("@")[0]
        opts = {k: self._expand(v) for k, v in step.get("with", {}).items()}
        if name == "actions/checkout":
            return self._checkout()
        if name == "actions/upload-artifact":
            return self._upload(opts)
        if name == "actions/download-artifact":
            return self._download(opts)
        if name == "actions/setup-python":
            return True
        raise NotImplementedError(name)

    def _checkout(self):
        # Like the real action: whatever was in the workspace is removed
        shutil.rmtree(self.ws)
        self.ws.mkdir()
        files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT,
                               capture_output=True, text=True, check=True).stdout.splitlines()
        for f in files:
            if (ROOT / f).is_file():
                (self.ws / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / f, self.ws / f)
        if self.on_checkout:
            self.on_checkout(self.ws)
        return True

    def _upload(self, opts):
        src, dest = self.ws / opts["path"], self.artifacts / opts["name"]
        if not src.exists():
            return opts.get("if-no-files-found") != "error"
        if dest.exists():
            if opts.get("overwrite", "").lower() != "true":
                self.output += f"artifact {opts['name']} already exists\n"
                return False
            shutil.rmtree(dest)
        dest.mkdir()
        copy(src, dest / src.name)
        return True

    def _download(self, opts):
        src = self.artifacts / opts["name"]
        if not src.exists():
            return False
        shutil.copytree(src, self.ws / opts.get("path", "."),
                        copy_function=copy, dirs_exist_ok=True)
        return True
