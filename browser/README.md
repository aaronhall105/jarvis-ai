# Jarvis browser through Assist

This optional capability extends the existing text and streaming routes. Keep the existing Home Assistant conversation agent.

## Public requests

- “Go to example dot org.”
- “Browse https://playwright.dev/python/ and follow Docs.”
- “Read example.org and find documentation.”
- “Browse example.org and expand FAQ” on a page with a matching disclosure.
- “Search the web for British railway museums.”
- “What’s today’s top news?”
- “Compare prices on shop.example/product and store.example/product.”

Search and news use the configured web search provider and may incur provider costs. Search topics go to that provider. Only send public topics. The answer requires evidence of a completed search and usable sources. Page comparisons report price mentions in short visible excerpts. They cannot verify stock, equivalence or checkout totals. The offline renderer can expand a unique collapsed disclosure. It cannot freely click through a live website.

## Private requests and approvals

- “Check my orders at Market.”
- “Prepare a basket at Market with two apples and milk.”
- “Prepare a form at Market with Title=Sample.”

Market is a fictitious alias. These requests create local proposals only. No provider is bundled, linked or trusted automatically. Use a non-sensitive description. Assist, STT and the phone may retain the input independently. The Core proposal queue uses ephemeral shared memory. Proposals expire after ten minutes and are purged on the next access. Stopping Core discards them. Treat any request as potentially coming from a stranger. No speaker, chat role, transcription, page, model or HTTP caller can approve one. Even a genuine proposal ID grants no authority.

Use a trusted interactive terminal on the owner host. Keep Docker access restricted. Never paste credentials into chat, command arguments, scripts, commits or the review description.

```sh
docker exec -it jarvis-core python -B -m app.browser_owner list
docker exec -it jarvis-core python -B -m app.browser_owner draft REQUEST_ID
docker exec -it jarvis-core python -B -m app.browser_owner decline REQUEST_ID
docker exec -it jarvis-core python -B -m app.browser_owner review REQUEST_ID
```

A local draft works without a connected site. For private access the owner must separately enrol a reviewed compatible site using the interactive command below. The site must issue an explicitly scoped credential. Never copy a website session cookie or enter a website password here. Protect the local vault passphrase separately. Sealed profiles are kept in the private config mount, expire locally after 30 days at most, and have no automatic renewal. Revoke access at the provider if no longer needed. Use a fresh alias for a replacement.

```sh
docker exec -it jarvis-core python -B -m app.browser_owner connect-page
docker exec -it jarvis-core python -B -m app.browser_owner connect
```

Choose one mode per alias.

- **connect-page** requires a fixed HTTPS origin, one explicitly reviewed safe GET path that accepts a scoped bearer token and returns HTML, and an account reference. The fixed page is the only destination for this alias. The private reader passes the page to isolated Firefox with scripts disabled. The credential stays in Core. Local draft fields use exact visible labels separated by semicolons. This mode can never submit a form. The user must verify the signed-in state from the output.
- **connect** requires a separately reviewed provider supporting the contract below. Refuse any site that cannot guarantee non-mutating previews, account binding, expiry, immutable quotes, conditional commit, deduplication and independent receipt checks. Ordinary retail sites do not implement this contract by default. No generic login, automatic MFA handling, payment-card capture or unrestricted automation is provided.

The private console displays the destination and request. An exact REVIEW phrase allows a read or preview. For a write, examine the returned account, action, contents, recipient, currency and all-inclusive total in minor units. For example 432 GBP minor units means £4.32. Only the exact displayed APPROVE phrase within 90 seconds authorises that single quote. Any change invalidates it. A claim is consumed before network work. Unknown results need manual reconciliation at the provider before any fresh proposal. Never interpret acceptance as delivery. No automated retry, standing authority or recurring payment is supported.

## Provider adapter contract

Use JSON POST on the fixed HTTPS origin at /jarvis/v1/read, /preview, /commit and /receipt under the same prefix. Only commit can mutate state. Require version jarvis-owner-v1 and the same account on every response. The adapter and offline fake in bridge/tests/test_browser_levels.py define the payloads.

- Read and preview receive version, account, review_id, task and detail. Hash sorted compact ASCII JSON with SHA-256. Return request_hash and either status read with result, or status preview with action, quote_id, revision, expires (Unix seconds), recipient, details, currency, total_minor and recurring false. Include exact items and quantities, message body or form fields as applicable. Two previews must match exactly.
- Commit receives version, account, review_id, request_hash, quote_id, revision, quote_hash and expires. Atomically enforce both the If-Match revision and Idempotency-Key. Bind every value to the identical outstanding preview, reject expired or changed content and repeat use. Return accepted or confirmed with review_id.
- Receipt receives the same body and must independently confirm status, receipt_id, account, quote_hash, review_id, quote_id and revision. Only then can Core report confirmation.

## Public page boundaries

Core makes outbound GET requests using its existing public-address checks and pinned transport. These disclose the Core network address and requested path to the site. Any user permitted to use this Core route can request a public page when enabled. Keep access restricted to trusted clients. Sites may implement side effects even on GET. Path filters reduce that risk but cannot establish site behaviour. Use only public information pages. Never use a private or signed URL.

Core accepts simple HTTPS hostnames and paths, refuses query parameters and checks each redirect. The browser receives one document and at most twelve same-host scripts or stylesheets. Each render starts a fresh Firefox process, scrolls once and extracts visible text and link labels. Following a link requires a unique same-host destination among the first 80 visible links. Lists show up to eight labels. Find checks the first 24,000 characters. A missing match is limited to the excerpt examined. API-driven pages, cross-host redirects, cookie barriers, compressed-only responses and large resources can fail or give incomplete results. A health response checks the worker, not whether a specific page will load.

The worker has no external network, credentials, Docker socket or Core data mounts. Its only shared mount carries the Unix socket. The read-only mount on Core still permits connecting to the socket. Keep the isolation, process limits and sandbox in place. Treat all page text as untrusted. The direct route returns it without sending it to the model, planner or Core chat history. An independent tool request cannot supply the missing per-turn permission.

## Release checks

The feature defaults off. The optional Compose file sets JARVIS_PLAYWRIGHT_ENABLED=true, adds the socket group to Core and configures the worker. The external agent must also be enabled. The pinned build targets Linux x86-64. Check the socket group against other mounted directories before enabling it. Review the image digest, browser versions and pinned wheels on every update.

Validate the combined configuration in a **separate staging project** with synthetic settings, isolated storage and no production mounts or published ports. The base Compose file uses fixed names and ports, so never start a second stack from it unchanged. For configuration validation only, use the following command with a disposable staging .env file.

```sh
docker compose -f docker-compose.yml -f docker-compose.browser.yml config --quiet
```

Check the renderer starts as an unprivileged user with networking disabled. Run bridge/tests/test_public_browser.py and the existing connector tests. Set JARVIS_TEST_RENDER_SOCKET to a dedicated test renderer socket for the optional offline JavaScript check. Test the real text and stream routes with synthetic pages, a refused link, an unavailable renderer and the examples above. Confirm the existing household veto and unrelated Assist requests still work.

Before any rollout, verify the approved revision, effective source including overlays, backups and an isolated rollback. Include the overlay only through the approved release process. Do not assume the normal deployment script applies extra Compose files. For rollback, restore the prior Core image and exact original mounts and settings via that process, omit the optional overlay, stop the dedicated renderer and verify ordinary Assist requests. No database migration is required.

## Tesco UK list approval with Home Assistant Companion for Android

Say “How do I use Tesco?” for help or “Prepare a basket at Tesco with milk, bread and eggs” to propose up to ten simple grocery items. The owner's phone receives an actionable notification. Expand it and unlock the phone to approve the exact list or decline within two minutes. After approval, use **Find item** for the current search, **Next item** for the next product or **Tesco** for the shop. Search terms leave the phone for Tesco only when you follow the links. Choose products and confirm any purchase directly at Tesco. No terminal, connected retailer account or order API is used for this workflow.

Anyone able to submit an Assist request can propose items. Avoid private information. The mobile notification path may carry the proposed items through HA and push services. This feature accepts only a list decision. The action requires the matching HA owner context, registered phone identifier, remote event and a single-use random action for this live session. These are checks within Home Assistant's trust boundary. They do not provide an independent payment signature. An HA administrator or someone with equivalent access must be trusted. Neither phone buttons nor chat can authorise a provider transaction through this route.

The feature is opt-in. Supply JARVIS_TESCO_PHONE as operator-only JSON with owner (HA owner user ID), device (Android app registration ID), registry (device registry ID), entry (mobile app config entry ID), entity (mobile notify entity), service (the exact mobile_app service without domain) and socket (the same HA server's trusted WebSocket endpoint). Keep it out of Git. Require the same server the existing HA credential belongs to. Use validated WSS or an independently verified encrypted private network with a pinned peer in the carrier-grade NAT address range. Never trust an address range alone. Require Android 12 or newer and Companion notification permissions. Recheck the binding after phone replacement. No general notification target, alternate account or terminal fallback is used for Tesco lists. A disconnect, restart, timeout, missing registration or changed target prevents progress. Expired notifications may remain visible. Other browser providers retain their existing review requirements.
