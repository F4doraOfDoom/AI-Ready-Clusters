"""Package the portable stack and disposable tests without reading Git or walking the checkout."""

import gzip
import hashlib
import io
import re
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Only reviewed sources belong here. In particular, never glob the rendered
# manifests, local overrides, console fixtures or acceptance evidence.
SOURCES = {
    "": ".gitignore deploy test-e2e",
    "stack": "README.md config.yaml render.py smoke.py vmcp.yaml",
    "stack/chain": """
        adapter.py app.py broker.py client.py forward.sh gateway.py login.py
        negative.py network.py policy.py probe.py ready.py setup.py sidecar.py suite.py
    """,
    "stack/envoy": "base.yaml install.py redis.py",
    "stack/keycloak": "keycloak.yaml realm.py",
    "stack/shop": """
        acceptance.py activate approved.py bindings.py catalog.json configure.py deploy.py
        employee.py employee_check.py events.py infra.py library.py projection.py
        routing.py runtime_check.py services.py stop-forward storage.py stores.py translate.py
        warm.py web_check.py webapp.py workflow.py workloads.py
    """,
    "stack/shop/web": """
        GC-01.svg GC-02.svg GC-03.svg GC-04.svg GC-05.svg GC-06.svg
        employee.css employee.html employee.js index.html shop.css shop.js
    """,
    "acceptance": """
        .gitattributes .gitignore AGENTS.md Makefile README.md ca.sh cleanup dc.sh
        dc.yaml init.sh isolated.yaml labctl package.py packages.sh preview
        provision.py requirements.txt start.sh test-e2e users.py
    """,
    "acceptance/storefront": ".gitignore README.md release.py verify.py",
    "acceptance/tests": "test_broker.py test_contract.py test_render.py test_shop.py",
}
PRIVATE = re.compile(
    rb"-{5}BEGIN [^-]*PRIVATE KEY|/(?:Users|home)/|[a-z0-9]+[.]dev\b|eyJ[\w-]{32,}[.]"
)


def package(root: Path) -> tuple[bytes, int]:
    """Validate every source before writing an archive, even under python -O."""
    root = root.resolve()
    files = [Path(folder, name) for folder, names in SOURCES.items() for name in names.split()]

    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w") as tar:
        for relative in sorted(files):
            path = root / relative
            if not path.is_file() or path.resolve() != path:
                raise ValueError(f"Missing or linked source: {relative}")
            data = path.read_bytes()
            if PRIVATE.search(data):
                raise ValueError(f"Private material in {relative}")
            # Build fresh headers to avoid recording local names, ownership and timestamps.
            member = tarfile.TarInfo(f"ai-ready-clusters/{relative.as_posix()}")
            member.size = len(data)
            member.mode = 0o755 if path.stat().st_mode & 0o100 else 0o644
            tar.addfile(member, io.BytesIO(data))
    return gzip.compress(output.getvalue(), mtime=0), len(files)


if __name__ == "__main__":
    archive, count = package(ROOT)
    target = ROOT / "ai-ready-clusters.tar.gz"
    if target.is_symlink():
        raise ValueError("Refusing to overwrite a linked archive")
    target.write_bytes(archive)
    print(count, "files", hashlib.sha256(archive).hexdigest())
