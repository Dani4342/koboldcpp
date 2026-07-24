# MTP multi-worker batching design

## Scope

Extend KoboldCPP's existing continuous-batching worker so built-in MTP can run
with a configured number of simultaneous requests. Preserve the legacy
single-request path and reject unsupported external draft-model batching.

## Evidence and root cause

The valid four-request MTP-off run completed in a 14.98/30.08/45.19/59.90
second staircase. Its profile enabled SmartCache. Python declared the request
batchable, while `batch_inputs_eligible()` rejected SmartCache and Python
silently fell back to the legacy generator. MTP is rejected earlier by both
Python and C++ and the shared speculative state is initialized for one
sequence.

## Selected approach

Keep the existing KoboldCPP batch scheduler and mirror the vendored
`tools/server/server-context.cpp` speculative algorithm inside each batch
slot. `common_speculative` already indexes MTP recurrent state by sequence;
initialize it for the main context's sequence count and give every request
its own draft list, verification indexes, sampler checkpoint, prompt/KV
checkpoint, and metrics. Sequence zero remains reserved for legacy generation;
batch slots use sequence IDs 1 through the configured slot count.

This is smaller and safer than importing the whole llama.cpp server scheduler.
Simply removing eligibility guards is invalid because the current global
draft/checkpoint state is single-sequence.

## State and invariants

- Worker count comes only from `continuous_batching_slots`; no four-slot
  constants.
- A slot is the sole owner of its request state from allocation through
  release.
- Target and MTP draft sequence IDs match the slot ID.
- A sampled pending token is emitted but not yet committed to target KV.
- A verification batch contains that pending token followed by the slot's
  MTP draft.
- After verification, the target and draft contexts retain the pending token
  plus accepted verification tokens, except the final newly sampled token,
  which becomes the next pending token.
- If recurrent/full-state rollback cannot remove a rejected suffix directly,
  restore the slot's target, draft, prompt, and sampler checkpoints and replay
  only the accepted result on the next iteration.
- Finish, abort, disconnect, EOS, custom stop, error, and slot reuse clear both
  target and draft sequences plus all slot-owned speculative state.
- One slot's failure cannot mutate another slot's sequence or sampler.

## Eligibility and diagnostics

Use one explicit reason at each eligibility boundary. Python and C++ log
request ID, reason, and whether fallback occurred. The batch worker logs slot
allocation/release, active count, and one compact composition record per decode
iteration. MTP diagnostics include proposed, accepted, and rejected counts.
SmartCache remains incompatible; generated batching profiles disable it.

## Validation

Source-level tests pin eligibility and profile serialization, including
UTF-8 without BOM and omitted default MTP draft amount. Runtime tests require
mixed-slot decode evidence, not merely completed requests. They cover
MTP-off/default-MTP, divergent lengths/seeds, EOS/stop, abort, slot reuse,
forced rejection/rollback, invalid configuration, and configurable worker
counts. Release acceptance adds 4x256, 4x1024, higher-worker smoke, and
4x16765 runs, followed by randomized configuration benchmarks.

## Build and release

Build the exact branch commit with the project's Windows Vulkan GitHub Actions
toolchain. Rename the Vulkan-only PyInstaller artifact, record SHA-256, create
four non-destructive profiles, machine-readable results, a source bundle, and
reproducible launch/build/test commands. The original executable and user
profiles are never modified.
