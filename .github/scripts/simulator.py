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


def runtime_available(runtimes, major):
    return any(
        runtime["isAvailable"]
        and runtime["identifier"].startswith(f"com.apple.CoreSimulator.SimRuntime.iOS-{major}-")
        and tuple(map(int, runtime["version"].split("."))) >= (18, 4)
        for runtime in runtimes
    )


def installed_runtimes():
    return json.loads(subprocess.check_output(
        ["xcrun", "simctl", "list", "runtimes", "--json"], text=True
    ))["runtimes"]


def write_runtime_availability(major):
    available = runtime_available(installed_runtimes(), major)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
        stream.write(f"available={str(available).lower()}\n")
    if not available:
        message = (
            f"iOS {major} tests did not run because this job has no supported iOS {major} runtime. "
            "Run the documented check on a host with that runtime installed. "
            f"Automatic provisioning is tracked in #{'56' if major == '18' else '57'}."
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
    parser.add_argument("operation", choices=("runtime-availability", "resolve", "prepare", "cleanup"))
    parser.add_argument("--preboot", action="store_true")
    arguments = parser.parse_args()
    if arguments.operation == "runtime-availability":
        write_runtime_availability(os.environ["IOS_MAJOR"])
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
