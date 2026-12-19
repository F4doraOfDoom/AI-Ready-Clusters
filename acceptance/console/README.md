# Restricted Keycloak console fixture

This example reproduces the route policy and synthetic realm independently of the employee issuer. It uses example hostnames and fixed example record IDs. The lab test command never publishes a hostname or installs this optional example.

1. In an isolated disposable pod, mount [the realm](console-lab-realm.json) under the Keycloak import directory. Supply unique random CONSOLE_OWNER and CONSOLE_VISITOR values at runtime through a secret store. Keep the placeholders in the import file. Never share the verifier accounts.
2. Use Keycloak 26.8.3 with a fresh ephemeral database and the following arguments. Only the proxy in the same pod should reach the HTTP listener. The import resets on recreation with this database.
   ```sh
   kc.sh start --import-realm --cache=local --db=dev-mem \
     --http-host=127.0.0.1 --http-enabled=true --hostname=https://console.example.test \
     --hostname-strict=true --proxy-headers=xforwarded --proxy-trusted-addresses=127.0.0.1/32
   ```
3. Mount [the Envoy configuration](envoy.yaml) in a dedicated sidecar with a matching TLS certificate and key at its configured paths. Use default-deny network policies. Keep this pod private. Test with a trusted local certificate and matching SNI and Host. The separately operated demo uses an outbound tunnel with origin certificate validation. Its connector configuration is intentionally absent.
4. Open the root in a browser. Follow native login, open Users and select the visitor. Change the first name and save, reload to confirm, then restore and verify. In a separate session the visitor must see no Users menu. An unauthenticated PUT to the visitor must return 401 and an ordinary authenticated PUT must return 403. Other administrative mutations and master routes must return 404.

The console shell and sign-in assets are public on the hosted demo. Keycloak checks bearer roles for data and edits. The proxy permits an administrative PUT only to the visitor ID. This constrains the record, not individual profile fields. The underlying manage-users role is broader. Never expose the upstream listener or add real users, federation or other realms to this fixture. Registration and password recovery are disabled.

The hosted check used the browser for login and opening the form, then the authenticated HTTP API for the reversible edit. No personal account is provisioned by this example. Remove the external mapping before retiring a hosted origin.
