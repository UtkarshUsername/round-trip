import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import experiment


def output_path(label: str) -> Path:
    now = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    return Path("runs") / f"{now}-{label}"


def parse_routes(values: list[str] | None, families: list[str]) -> dict:
    if not values:
        return {family: experiment.default_routes(family) for family in families}

    routes = {}
    for value in values:
        route = tuple(part.strip().lower() for part in value.split(">"))
        for name, family in experiment.FAMILIES.items():
            if len(route) >= 2 and all(part in family.FORMATS for part in route):
                break
        else:
            raise ValueError(f"Invalid route {value!r}. Use formats from one family, e.g. xlsx>csv>xlsx")
        if name not in families:
            raise ValueError(f"Route {value!r} requires the {name} family")
        family_routes = routes.setdefault(name, [])
        if route not in family_routes:
            family_routes.append(route)
    return routes


def print_summary(manifest: dict, output: Path) -> bool:
    print(f"Seed {manifest['seed']} | {len(manifest['cases'])} generated cases")
    print(
        f"{'Route':38} {'Runs':>5} {'Content':>8} {'Bytes':>6} "
        f"{'Unexpected':>10} {'Uncertain':>9} {'Errors':>6}"
    )
    has_errors = False
    for route, counts in experiment.summarize(manifest).items():
        print(
            f"{route:38} {counts['cases']:5} {counts['changed']:8} {counts['bytes']:6} "
            f"{counts['unexpected']:10} {counts['uncertain']:9} {counts['errors']:6}"
        )
        has_errors |= bool(counts["errors"])

    source_changes = sum(
        bool(source["differences"])
        for case in manifest["cases"] for source in case["sources"].values()
    )
    print(f"Sources changed while being generated: {source_changes}")
    print(f"Results: {output / 'results.json'}")
    example = next(iter(manifest["cases"]), None)
    if example is not None:
        print(f'Inspect: roundtrip show "{output}" {example["id"]}')
    return has_errors


def find_case(manifest: dict, case_id: str) -> dict:
    for case in manifest["cases"]:
        if case["id"] == case_id:
            return case
    raise ValueError(f"Case {case_id!r} does not exist in this run")


def print_differences(differences: list[dict]) -> None:
    for difference in differences:
        assessment = f" [{difference['assessment']}]" if "assessment" in difference else ""
        before = json.dumps(difference["before"], ensure_ascii=True)
        after = json.dumps(difference["after"], ensure_ascii=True)
        print(f"    {difference['feature']} at {difference['location']}: {before} -> {after}{assessment}")


def show_case(case: dict, selected_route: str | None) -> None:
    if selected_route is not None and selected_route not in case["routes"]:
        raise ValueError(f"Route {selected_route!r} does not exist in this case")
    print(f"{case['id']} | seed {case['seed']} | {case['profile']}")
    for source in case["sources"].values():
        print(f"  Generated {source['artifact']['path']}")
        print_differences(source["differences"])
    for route, result in case["routes"].items():
        if selected_route is not None and route != selected_route:
            continue
        print(f"  {route}")
        for index, step in enumerate(result["steps"], 1):
            converter = step["converter"]
            print(f"    Step {index}: {step['artifact']['path']} ({converter['name']})")
            print_differences(step["differences"])
        if error := result.get("error"):
            print(f"    ERROR at {error['stage']}: {error['type']}: {error['message']}")
            continue
        print(f"    Final differences: {len(result['final_differences'])}; "
              f"bytes changed: {'yes' if result['final_bytes_changed'] else 'no'}")
        print_differences(result["final_differences"])


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="Run repeatable file conversion experiments")
    commands = root.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Generate cases and run conversion routes")
    run.add_argument("--seed", type=int, default=42)
    run.add_argument("--cases", type=int, default=10, help="Number of cases per family")
    run.add_argument("--family", choices=experiment.FAMILIES, action="append")
    run.add_argument("--route", action="append", help="A quoted route such as 'xlsx>csv>xlsx'")
    run.add_argument("--output", type=Path)
    show = commands.add_parser("show", help="Inspect the differences and artifacts for one case")
    show.add_argument("run", type=Path)
    show.add_argument("case")
    show.add_argument("--route")
    replay = commands.add_parser("replay", help="Regenerate one case and rerun its routes")
    replay.add_argument("run", type=Path)
    replay.add_argument("case")
    replay.add_argument("--output", type=Path)
    return root


def main(argv: list[str] | None = None) -> int:
    command = parser()
    args = command.parse_args(argv)
    try:
        if args.command == "run":
            if args.cases < 1:
                raise ValueError("--cases must be positive")
            families = list(dict.fromkeys(args.family or experiment.FAMILIES))
            routes = parse_routes(args.route, families)
            cases = experiment.make_cases(args.seed, args.cases, list(routes))
            output = args.output or output_path("run")
            manifest = experiment.run(args.seed, cases, routes, output)
            return int(print_summary(manifest, output))

        manifest = experiment.read_manifest(args.run)
        case = find_case(manifest, args.case)
        if args.command == "show":
            show_case(case, args.route)
            return 0

        family = case["family"]
        if family not in experiment.FAMILIES or not re.fullmatch(rf"{family}-[0-9]+", case["id"]):
            raise ValueError("Invalid case identifier in saved run")
        replay_case = experiment.Case(**{
            field: case[field] for field in ("id", "seed", "family", "profile")
        })
        routes = parse_routes(list(case["routes"]), [family])
        output = args.output or output_path("replay")
        replay = experiment.run(manifest["seed"], [replay_case], routes, output)
        if replay["environment"] != manifest["environment"]:
            print("Replay environment differs from the original. See both results.json files.",
                  file=sys.stderr)
        return int(print_summary(replay, output))
    except (OSError, ValueError) as error:
        command.exit(2, f"roundtrip: {error}\n")
