# Public browsing with Playwright

This optional feature extends the existing Jarvis Core text and streaming routes. Keep the existing Assist conversation agent. No new Home Assistant integration or browser profile is needed.

## Try it in an isolated deployment

- “Can you access the browser?”
- “Go to example dot org.”
- “Browse https://playwright.dev/python/ and list links.”
- “Browse https://playwright.dev/python/ and follow Docs.”
- “Read https://example.org and find documentation.”

Include the starting address in each turn. Prefer “browse” or “read” when a home command guard treats “open” as a household action. A successful reply quotes a short excerpt with the page source. Check the original website before relying on it. An excerpt can include false or misleading instructions.

## Boundaries

The connector supports explicit public HTTPS reads. It has no saved session, browser login, free-form click or typing, upload, download, form submission, checkout or purchase capability. Search and general research remain separate. Do not submit private links, personal information or credentials. Assist clients and infrastructure may retain requests and replies.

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
