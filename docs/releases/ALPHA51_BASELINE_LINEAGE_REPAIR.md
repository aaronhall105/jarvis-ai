# Alpha51 baseline reference after the approved squash merge

PR155's approved head was `d8d4756dc49e121d9e1faa53ba403d254b8c6b5d`.
Its authorized squash merge is `f708d9564fbe14f797cbbae3c205d270f4cd5fc4`.
Both have exactly the same Git tree:
`c267e2adefba28e7fb0a7c24014498f676eb7a22`.
The only parent of the squash is the previously verified canonical head,
`8c4ee2e63e8a01194c7611675a3800ca29a4d4bc`.

The merged [CI run](https://github.com/aaronhall105/jarvis-ai/actions/runs/47497570982)
passed Android and quality/security checks but correctly failed the mandatory
product baseline test: its `exact_source.commit` referred to PR-only commit
`d6a28851d2dec4400094257c8fef8f309f6aa818`. The original feature branch was
automatically removed after the squash merge. A fresh canonical checkout cannot
retrieve that commit through its fetched history. The development checkout had
retained the object, so its local check did not expose the problem. This is a
reference-retention defect, not a difference between approved and merged code.
[Merged CodeQL](https://github.com/aaronhall105/jarvis-ai/actions/runs/47497570968)
passed. Signing and release remain blocked until the repair is separately
approved, merged and green on its actual canonical commit.

## Minimal repair and unchanged protections

Change only `release_assertions.exact_source.commit` to the approved merge
`f708d9564fbe14f797cbbae3c205d270f4cd5fc4`, which is now a durable ancestor of
the canonical branch. Every protected file is byte-identical at the old and new
reference, as well as in this repair's working tree:

| Protected source | Identical SHA-256 at both references |
| --- | --- |
| ChatHistoryActivity.java | `c3c6e716e514ddeb32cf4c2e24e99b4e9f5b108dabbcd4f4d45f840837fde392` |
| ProactiveActivity.java | `56141efe760e1f90c26f002cba1bb78c00e7a7a3a8a622e202a70ff45765a0c4` |
| JarvisWearActivity.java | `e25506c24cba8d9651f37541fa0dceeabdf783078bacec0ae0f2ae39718437e8` |
| WearChannelManager.java | `331b871f72f0467392f3cc2f52f4a8c65e8be938e16afce9d44200ef7ff4727d` |
| WearVoiceService.java | `c0ab7900746e94910c98c39fb7636d6e5d81173221638f6610878d5f2e4ef829` |
| WearWireProtocol.java | `0f460c78f2d270ee7df130ba9704beeabeca37aabd92d20f5806d6b60ed0f5e7` |

No application/backend/Watch source, release identity, signer, keys, storage,
installed APK provenance, protected file list, digest, required/forbidden marker,
verifier, test or workflow changes. No branch-protection bypass, restore of an
obsolete branch, tag creation or relaxed baseline is involved. This document
records the change; the only machine-consumed change is that single reference.

## Verification

- Cloned only `jarvis/unified-production` from GitHub into a new isolated checkout.
- Confirmed that the old PR-only object is absent and reproduced all six missing
  reference failures with the unmodified verifier.
- Applied only the proposed reference change in that disposable checkout: all
  assertions, Android identity and release-workflow verification passed.
- Temporarily changed each protected file by one byte sequence, one at a time,
  only in the disposable checkout. Every change was rejected by the existing
  exact-source check, and each file was restored afterward.
- All seven existing baseline tests passed unchanged. Full CI and CodeQL for
  the repair are recorded on its PR; no canonical success is claimed before its
  separately authorized merge and post-merge checks.

The reference remains reachable after another squash because it points to the
repair's existing canonical parent, not a new PR-only commit. Future source-pin
reviews must account for squash retention and test from a canonical-only clone.

This repair does not authorize production signing, publication, deployment or
installation. The installation path remains the existing Jarvis Updates page.
