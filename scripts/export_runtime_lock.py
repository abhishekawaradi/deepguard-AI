"""Export exact versions for the dependency closure installed in this venv.

Run with the Python interpreter whose environment should be locked:
    python scripts/export_runtime_lock.py

The resulting lock is intentionally environment-specific (Python/platform and
CPU/CUDA stack). Keep requirements.txt as the portable constraint source.
"""

from __future__ import annotations

from collections import defaultdict, deque
from importlib import metadata
from pathlib import Path
import sys

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "requirements.txt"
OUTPUT = ROOT / "requirements.lock"


def main() -> int:
    environment = default_environment()
    selected_extras: dict[str, set[str]] = defaultdict(set)
    included: set[str] = set()
    processed_extras: dict[str, set[str]] = defaultdict(set)
    pending: deque[str] = deque()
    root_requirements: dict[str, Requirement] = {}

    for raw_line in SOURCE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        requirement = Requirement(line)
        name = canonicalize_name(requirement.name)
        root_requirements[name] = requirement
        selected_extras[name].update(requirement.extras)
        pending.append(name)

    while pending:
        name = pending.popleft()
        extras = selected_extras[name]
        if name in included and extras.issubset(processed_extras[name]):
            continue
        try:
            distribution = metadata.distribution(name)
        except metadata.PackageNotFoundError as exc:
            raise SystemExit(f"Required package is not installed in this environment: {name}") from exc

        installed_version = distribution.version
        direct_requirement = root_requirements.get(name)
        if direct_requirement and not direct_requirement.specifier.contains(installed_version, prereleases=True):
            raise SystemExit(
                f"Installed {name}=={installed_version} does not satisfy "
                f"requirements.txt constraint {direct_requirement.specifier}."
            )
        included.add(name)
        processed_extras[name].update(extras)

        marker_extras = {"", *extras}
        for raw_dependency in distribution.requires or []:
            dependency = Requirement(raw_dependency)
            if dependency.marker and not any(
                dependency.marker.evaluate({**environment, "extra": extra}) for extra in marker_extras
            ):
                continue
            dependency_name = canonicalize_name(dependency.name)
            if dependency_name not in included:
                selected_extras[dependency_name].update(dependency.extras)
                pending.append(dependency_name)

    lines = [
        "# Exact dependency closure exported from the active Python environment.",
        f"# Platform: {environment['sys_platform']} | Python: {sys.version.split()[0]} | machine: {environment['platform_machine']}",
        "# CPU/CUDA and platform-specific packages may differ; regenerate in the target environment.",
        "",
    ]
    for name in sorted(included):
        distribution = metadata.distribution(name)
        lines.append(f"{distribution.metadata['Name']}=={distribution.version}")

    OUTPUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {len(included)} installed runtime packages to {OUTPUT.name}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
