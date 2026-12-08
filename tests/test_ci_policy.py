import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
TRUSTED_RUNS_ON = "[self-hosted, Linux, X64, jan-lxc]"
ALLOWED_TRIGGERS = {"push", "workflow_dispatch"}
FORBIDDEN_TRIGGERS = {
    "pull_request",
    "pull_request_target",
    "pull_request_review",
    "pull_request_review_comment",
    "workflow_run",
}

FIX = (
    "This public repo runs CI on a persistent self-hosted runner. "
    "Untrusted PR code must not reach it. "
    "Keep triggers to push and workflow_dispatch, "
    f"set runs-on to the static list {TRUSTED_RUNS_ON} with no ${{{{ }}}} expression, "
    "and set permissions.contents to read."
)


def _strip_yaml_comments(text: str) -> str:
    kept: list[str] = []
    for line in text.splitlines():
        in_single = False
        in_double = False
        cut = len(line)
        for index, char in enumerate(line):
            if char == "'" and not in_double:
                in_single = not in_single
            elif char == '"' and not in_single:
                in_double = not in_double
            elif char == "#" and not in_single and not in_double:
                cut = index
                break
        kept.append(line[:cut].rstrip())
    return "\n".join(kept) + "\n"


def _top_level_value(text: str, key: str) -> tuple[str, list[str]] | None:
    prefix = f"{key}:"
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith(" ") or line.startswith("\t"):
            continue
        stripped = line.strip()
        if stripped != prefix and not stripped.startswith(prefix):
            continue
        inline = stripped[len(prefix) :].strip()
        base = len(line) - len(line.lstrip(" "))
        body: list[str] = []
        for follower in lines[index + 1 :]:
            if not follower.strip():
                continue
            indent = len(follower) - len(follower.lstrip(" "))
            if indent <= base:
                break
            body.append(follower)
        return inline, body
    return None


def _child_keys(body: list[str]) -> set[str]:
    if not body:
        return set()
    child_indent = min(len(line) - len(line.lstrip(" ")) for line in body)
    keys: set[str] = set()
    for line in body:
        indent = len(line) - len(line.lstrip(" "))
        if indent != child_indent:
            continue
        token = line.strip().split(":", 1)[0].strip()
        if token:
            keys.add(token)
    return keys


def _flow_items(value: str) -> set[str]:
    text = value.strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    return {item.strip() for item in text.split(",") if item.strip()}


def policy_violations(text: str) -> list[str]:
    stripped = _strip_yaml_comments(text)
    violations: list[str] = []

    trigger = _top_level_value(stripped, "on")
    if trigger is None:
        violations.append("workflow has no top-level on: block")
        triggers: set[str] = set()
    else:
        inline, body = trigger
        triggers = _flow_items(inline) if inline else _child_keys(body)
        forbidden = sorted(triggers & FORBIDDEN_TRIGGERS)
        if forbidden:
            violations.append(
                "remove untrusted trigger(s): " + ", ".join(forbidden)
            )
        unknown = sorted(triggers - ALLOWED_TRIGGERS - FORBIDDEN_TRIGGERS)
        if unknown:
            violations.append(
                "triggers may only be push and workflow_dispatch, found: " + ", ".join(unknown)
            )

    runs_on = [
        line.strip().split(":", 1)[1].strip()
        for line in stripped.splitlines()
        if line.strip().startswith("runs-on:")
    ]
    if not runs_on:
        violations.append(f"set runs-on to the static list {TRUSTED_RUNS_ON}")
    for value in runs_on:
        if "${{" in value or value != TRUSTED_RUNS_ON:
            violations.append(
                f"runs-on must be the static list {TRUSTED_RUNS_ON}, found: {value}"
            )

    permissions = _top_level_value(stripped, "permissions")
    if permissions is None:
        violations.append("set top-level permissions.contents to read")
    else:
        inline, body = permissions
        contents = [inline] if inline else []
        contents.extend(
            line.strip()
            for line in body
            if line.strip().startswith("contents:")
        )
        if "contents: read" not in contents:
            violations.append(
                "set permissions.contents to read, "
                f"found: {', '.join(contents) if contents else 'no contents key'}"
            )
        writable = [
            line.strip()
            for line in body
            if line.strip().endswith(": write") or line.strip() == "write-all"
        ]
        if inline in {"write-all", "contents: write"}:
            writable.append(inline)
        if writable:
            violations.append("remove write permissions: " + ", ".join(writable))

    return violations


class TrustedCiPolicyTests(unittest.TestCase):
    def test_workflows_stay_on_trusted_pushes(self) -> None:
        workflows = sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))
        self.assertTrue(workflows, f"expected workflow files in {WORKFLOWS}")
        problems: list[str] = []
        for path in workflows:
            problems.extend(
                f"{path.relative_to(ROOT)}: {item}"
                for item in policy_violations(path.read_text(encoding="utf-8"))
            )
        self.assertEqual(problems, [], FIX + "\n" + "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
