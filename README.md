# Jarvis AI

Jarvis is a personal assistant you run on your own server. Ask a question on
your phone, speak through your watch, or check your home through Home Assistant.
The server runs the assistant and keeps its conversation history. Some features
send requests to external providers and may cost money.

**Source version** `19.0.0-alpha55` · **Android build** `190570` · **Core** `3.7.0` · **Realtime protocol** `2`

[Install Jarvis](INSTALL.md) · [What changed](CHANGELOG.md) · [What was tested](TESTED.md) · [All guides](docs/README.md)

## What can I do?

| Try asking | What Jarvis uses |
| --- | --- |
| “I have 12 marbles.” Then “What if I add seven?” | The conversation so you can ask follow-up questions |
| “Remember that I prefer short answers.” | Personal memory, when enabled for your account |
| “Which lights are on?” | Live information from Home Assistant |
| “Turn off the kitchen lights.” | Device controls with permission and result checks |
| “Remind me tomorrow morning.” | Tasks, reminders and follow-ups |
| “What changed today? Show me the sources.” | Web search with links, when configured |
| “What's on my calendar?” | A connected calendar account with your permission |

These are examples. Available features depend on your devices, accounts and permissions.

## How the parts work together

- **Server (Core)** runs on Linux using Docker. It handles requests, memory,
  tasks and permissions. Keep model keys and private data here.
- **Android phone** opens the [owner inbox](android/jarvis-voice-client/OWNER.md) for approvals, shopping lists, account linking and local passwords. The classic interface and phone voice relay are excluded from the Alpha54 phone update.
  You can set it as your assistant or enable wake-word listening.
- **Wear OS watch** source remains available. Keep Alpha53 on your phone if the watch needs the voice relay.
- **Home Assistant** supplies device states and controls. With suitable sensors
  and cameras, Jarvis can also use room occupancy, imagery and household alerts.
- **Optional services** connect documents, web research, Google services and
  Outlook mail. An account needs setup and consent before Jarvis can use it.

For setup details, see [connected accounts](docs/INTEGRATIONS_ACCOUNTS_V1.md),
[web and external tools](docs/EXTERNAL_AGENT_PLATFORM.md) and the
[watch guide](docs/wear-endpoint-v1.md).

## Where should I start?

1. **New installation** — follow the [server setup](INSTALL.md). Start on a
   trusted network and check that Core is ready before connecting devices.
2. **Phone or watch** — check [published releases](https://github.com/aaronhall105/jarvis-ai/releases)
   for signed downloads. The source version above does not confirm a published
   APK or the version installed on your device. Update in place to keep data.
3. **Existing server** — [review the upgrade steps](INSTALL.md#updating-source-safely)
   before rebuilding. Keep your data, private settings and Docker Compose overrides.

## For maintainers

Use `jarvis/unified-production` for production. The [architecture guide](ARCHITECTURE.md)
explains how the parts communicate. The [product baseline](docs/JARVIS_PRODUCT_BASELINE.md)
lists the features a release must preserve. See [validation](TESTED.md) for what
still needs a real device or provider. The [developer gateway](docs/developer-mode.md) is optional.
Experimental self-development remains separate from everyday use.

| Folder | Contents |
| --- | --- |
| `bridge/` | Core and server tests |
| `android/jarvis-voice-client/` | Phone, watch and shared messages |
| `home_assistant/` | Home Assistant integrations and tests |
| `developer_gateway/` | Optional developer access |
| `tools/` and `.github/workflows/` | Checks, deployment and release automation |

[Contributing](CONTRIBUTING.md) · [Jarvis CI](https://github.com/aaronhall105/jarvis-ai/actions/workflows/jarvis-ci.yml) · [CodeQL](https://github.com/aaronhall105/jarvis-ai/actions/workflows/codeql.yml) · [Android releases](docs/ANDROID_OTA_RELEASES.md)

Keep credentials, databases, conversations, logs, household images and signing
keys outside Git. Follow the [security policy](SECURITY.md) to report a problem privately.
