# Rebuild the private deployment sources

Run from the repository root with a trusted private original.sha256.json,
the matching substitutions.private.json and a fresh absolute directory outside
the repository. Each output must match the original byte for byte.

```sh
python3 -I tools/jarvis_restore/build.py recovery/deployed-source "$ORIGINALS" "$SUBSTITUTIONS" "$DESTINATION"
```

The ha subtree contains custom components. The ubuntu subtree includes the
service entry points and Core and MCP bind overrides. Keep this output private.
Preview files are excluded. The build does not replace a running service.
Use the matching private installation records for service units, container
images, credentials, certificates, settings and databases. A failed build may
leave a partial directory. Never deploy an incomplete build.
