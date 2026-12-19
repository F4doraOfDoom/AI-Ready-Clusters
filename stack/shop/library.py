"""Only the disposable runner may install dependencies in its test namespace."""

import os
import sys
from pathlib import Path
from workloads import dependency_specs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "chain"))
from gateway import ns, proxy, put, run, secret


def verify_owner():
    assert (
        os.environ["RUN_ID"].startswith("arc-")
        and run(
            "get", "ns", "ad-test", "-o", "jsonpath={.metadata.labels.arc-owner}"
        ).decode()
        == os.environ["RUN_ID"]
    )


def wait(*args):
    print(run(*args, ns=ns).decode().strip())


def deps():
    verify_owner()
    claim, job = dependency_specs()
    put("PersistentVolumeClaim", "guitar-deps", claim)
    if not run("get", "job", "guitar-deps", "--ignore-not-found", "-o", "name", ns=ns):
        put("Job", "guitar-deps", job, "batch/v1")
    wait("wait", "--for=condition=complete", "job/guitar-deps", "--timeout=240s")


if __name__ == "__main__":
    deps()
