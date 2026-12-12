#!/usr/bin/env python3
"""Own one CI simulator across preparation, build, test, and cleanup steps."""
import argparse
import datetime
import json
import os
from pathlib import Path
import shlex
import subprocess


def simctl(*arguments):
    command = ["xcrun", "simctl", *arguments]
    print(datetime.datetime.now(datetime.timezone.utc).isoformat(), shlex.join(command), flush=True)
    subprocess.run(command, check=True, timeout=60)


def runtime_matrix(runtimes):
    legacy_installed = any(
        runtime["isAvailable"]
        and runtime["identifier"].startswith("com.apple.CoreSimulator.SimRuntime.iOS-18-")
        and tuple(map(int, runtime["version"].split("."))) >= (18, 4)
        for runtime in runtimes
    )
    rows = []
    if legacy_installed:
        rows.append({
            "name": "iOS 18 latest", "ios_major": "18", "preboot": False,
        })
    rows.extend([
        {"name": "iOS 26 latest", "ios_major": "26", "runtime_version": "26.5",
         "runtime_variant": "arm64", "preboot": True},
        {"name": "iOS 27 latest", "ios_major": "27", "preboot": True},
    ])
    for row in rows:
        row.update(runner="xcode-27", xcode_major="27", timeout_minutes=30)
    return {"include": rows}


def installed_runtimes():
    return json.loads(subprocess.check_output(
        ["xcrun", "simctl", "list", "runtimes", "--json"], text=True
    ))["runtimes"]


def write_matrix():
    matrix = runtime_matrix(installed_runtimes())
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
        stream.write(f"matrix={json.dumps(matrix)}\n")
    if not any(row["ios_major"] == "18" for row in matrix["include"]):
        message = (
            "iOS 18 tests were not scheduled because this image has no supported iOS 18 runtime. "
            "Run the documented iOS 18.6 check on a host with that runtime installed. "
            "Automatic provisioning is tracked in #56."
        )
        print(f"::warning::{message}", flush=True)
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as stream:
            stream.write(message + "\n")


def resolve(state_path, major):
    runtimes = [
        runtime for runtime in installed_runtimes()
        if runtime["isAvailable"]
        and runtime["identifier"].startswith(f"com.apple.CoreSimulator.SimRuntime.iOS-{major}-")
        and tuple(map(int, runtime["version"].split("."))) >= (18, 4)
    ]
    if not runtimes:
        raise ValueError(f"No available iOS {major}.x Simulator runtime was found")
    runtime = max(runtimes, key=lambda value: tuple(map(int, value["version"].split("."))))
    device = next(device for device in runtime["supportedDeviceTypes"]
                  if device["productFamily"] == "iPhone")
    udid = subprocess.check_output([
        "xcrun", "simctl", "create", "WKViewportCoordinator CI",
        device["identifier"], runtime["identifier"],
    ], text=True).strip()
    state_path.write_text(json.dumps({"udid": udid, "created": True}) + "\n")
    with Path(os.environ["GITHUB_ENV"]).open("a") as stream:
        stream.write(
            f"DESTINATION=platform=iOS Simulator,id={udid}\n"
            f"SIMULATOR_UDID={udid}\n"
            f"RESOLVED_IOS_VERSION={runtime['version']}\n"
        )
    print(f"Resolved simulator: {device['name']} iOS {runtime['version']} ({udid})", flush=True)


def prepare(state_path, destination, *, preboot):
    fields = dict(component.split("=", 1) for component in destination.split(","))
    udid = fields["id"]
    # resolve() records ownership before later steps can fail.
    if not state_path.exists():
        state_path.write_text(json.dumps({"udid": udid}) + "\n")
    if preboot:
        simctl("boot", udid)


def cleanup(state_path):
    if state_path.exists():
        state = json.loads(state_path.read_text())
        simctl("delete" if state.get("created") else "shutdown", state["udid"])
        state_path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("matrix", "resolve", "prepare", "cleanup"))
    parser.add_argument("--preboot", action="store_true")
    arguments = parser.parse_args()
    if arguments.operation == "matrix":
        write_matrix()
        return
    state_path = Path(os.environ["RUNNER_TEMP"]) / "ci-simulator.json"
    if arguments.operation == "resolve":
        resolve(state_path, os.environ["IOS_MAJOR"])
    elif arguments.operation == "prepare":
        prepare(state_path, os.environ["DESTINATION"], preboot=arguments.preboot)
    else:
        cleanup(state_path)


if __name__ == "__main__":
    main()
