# Read-only Assist pilot

This is an optional second conversation agent. Keep the existing integration and default pipeline in place. The pilot needs a compatible server with the dedicated read-only Assist stream. An ordinary Core health response alone is insufficient. This package does not install the server.

Build from the repository root into a new archive.

```sh
python3 tools/build_assist_pilot.py assist-pilot.tar.gz
```

Inspect the archive before use. It must contain only custom_components/jarvis_assist_pilot. Back up Home Assistant and confirm the recovery path before adding that directory. Do not run the in-place installer to deploy the pilot. New integrations may require a planned restart. Review startup automations, local intent handling and sentence triggers first.

Use an HTTPS endpoint you control and a separate randomly generated connector credential. Never enter a mobile, administrative or Home Assistant access token. The optional file pilot-ca.pem in the installed pilot directory is a public trust certificate for this connection only. No private keys belong in the component. Default HTTPS trust applies when the file is absent. Certificate changes require a new connection.

Setup sends a synthetic greeting to the dedicated endpoint, checks the response against the request ID and rejects redirects. In a secondary pipeline, choose the pilot and turn local intent preference off. Sentence triggers can still run before the conversation agent. Only try read-only requests after checking those triggers.

For rollback, stop using the secondary pipeline and return to the original agent. Preserve any held configuration, records and previous installations. Revoke the dedicated credential when the pilot is decommissioned.
