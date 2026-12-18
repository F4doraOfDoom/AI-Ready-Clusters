# Testing this repo

“Test this repo” means run `./test-e2e` from this folder, read the final stage summary, and report success only on exit 0 and a passing chain. Use `python3 -m unittest discover -s tests` separately for the offline contract test. It does not exercise Kubernetes. On an unsupported host report the missing prerequisites and do not fall back to the current kubeconfig. Never run with Python optimization, print bearer tokens, dump Secrets or expose ports. Do not use real identities, personal domains or public tunnels. Read README.md for dependencies, cleanup, and scope.
