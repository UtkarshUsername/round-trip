import json
import platform
from collections import Counter
from dataclasses import asdict, dataclass
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from random import Random

from . import images, tables

FAMILIES = {"tables": tables, "images": images}
SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Case:
    id: str
    family: str
    seed: int
    profile: str


def artifact(path: Path, root: Path) -> dict:
    contents = path.read_bytes()
    return {
        "path": path.relative_to(root).as_posix(),
        "bytes": len(contents),
        "sha256": sha256(contents).hexdigest(),
    }


def describe_conversion(destination: str, differences: list, output: Path, root: Path,
                        converter: dict) -> dict:
    return {
        "format": destination,
        "converter": converter,
        "artifact": artifact(output, root),
        "differences": [asdict(difference) for difference in differences],
    }


def default_routes(family_name: str) -> list[tuple[str, ...]]:
    family = FAMILIES[family_name]
    source = family.SOURCE_FORMAT
    return [(source, source)] + [
        (source, target, source) for target in family.FORMATS if source != target
    ]


def make_cases(seed: int, count: int, families: list[str]) -> list[Case]:
    result = []
    for name in families:
        profiles = FAMILIES[name].PROFILES
        for index in range(count):
            digest = sha256(f"{seed}:{name}:{index}".encode()).digest()
            case_seed = int.from_bytes(digest[:8], "big")
            result.append(Case(
                f"{name}-{index + 1:04}", name, case_seed, profiles[index % len(profiles)]
            ))
    return result


def run_case(case: Case, routes: list[tuple[str, ...]], root: Path) -> dict:
    family = FAMILIES[case.family]
    case_dir = root / case.id
    case_dir.mkdir()
    intended = family.generate(Random(case.seed), case.profile)
    result = {**asdict(case), "recipe": family.recipe(intended), "sources": {}, "routes": {}}
    decoded_sources = {}

    for route in routes:
        label = ">".join(route)
        route_dir = case_dir / "-".join(route)
        route_dir.mkdir()
        route_result = {"steps": []}
        result["routes"][label] = route_result
        source = route[0]
        stage = f"generate {source}"
        try:
            if source not in decoded_sources:
                original_path = case_dir / f"original.{source}"
                family.write(intended, original_path, source)
                decoded = family.read(original_path, source)
                result["sources"][source] = describe_conversion(
                    source, family.compare(intended, decoded, source),
                    original_path, root, family.converter(source),
                )
                decoded_sources[source] = decoded

            original = decoded_sources[source]
            before = original
            for index, (previous, target) in enumerate(zip(route, route[1:]), 1):
                stage = f"{previous}>{target} (step {index})"
                output = route_dir / f"{index:02}.{target}"
                family.write(before, output, target)
                after = family.read(output, target)
                route_result["steps"].append(describe_conversion(
                    target, family.compare(before, after, target),
                    output, root, family.converter(target),
                ))
                before = after
            if family is tables:
                final_changes = tables.compare(
                    original, before, route[-1], flattened="csv" in route[1:]
                )
            else:
                final_changes = family.compare(original, before, route[-1])
            route_result["final_differences"] = [
                {"feature": change.feature, "location": change.location,
                 "before": change.before, "after": change.after}
                for change in final_changes
            ]
            route_result["final_bytes_changed"] = (
                result["sources"][source]["artifact"]["sha256"]
                != route_result["steps"][-1]["artifact"]["sha256"]
            )
        except Exception as error:
            # Record converter failures as experimental results and continue other routes.
            route_result["error"] = {
                "stage": stage, "type": type(error).__name__,
                "message": str(error).replace(str(root.resolve()), "<run>"),
            }
    return result


def environment() -> dict:
    return {
        "python": platform.python_version(),
        "system": platform.system(),
        "machine": platform.machine(),
        "roundtrip": version("roundtrip-lab"),
        "converters": {
            name: {format_name: family.converter(format_name) for format_name in family.FORMATS}
            for name, family in FAMILIES.items()
        },
    }


def run(seed: int, cases: list[Case], routes: dict[str, list[tuple[str, ...]]],
        output: Path) -> dict:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    manifest = {
        "schema": SCHEMA_VERSION,
        "seed": seed,
        "environment": environment(),
        "cases": [run_case(case, routes[case.family], output) for case in cases],
    }
    pending = output / "results.json.tmp"
    pending.write_text(json.dumps(manifest, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    pending.replace(output / "results.json")
    return manifest


def read_manifest(output: Path) -> dict:
    manifest = json.loads((output / "results.json").read_text(encoding="utf-8"))
    if manifest.get("schema") != SCHEMA_VERSION:
        raise ValueError("Unsupported results schema")
    return manifest


def summarize(manifest: dict) -> dict[str, Counter]:
    summary = {}
    for case in manifest["cases"]:
        for route, result in case["routes"].items():
            counts = summary.setdefault(route, Counter())
            counts["cases"] += 1
            if "error" in result:
                counts["errors"] += 1
                continue
            counts["changed"] += bool(result["final_differences"])
            counts["bytes"] += result["final_bytes_changed"]
            assessments = {
                difference["assessment"]
                for step in result["steps"] for difference in step["differences"]
            }
            counts["unexpected"] += "unexpected" in assessments
            counts["uncertain"] += "uncertain" in assessments
    return summary
