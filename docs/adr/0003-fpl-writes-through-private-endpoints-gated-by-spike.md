# FPL writes use private endpoints, in one module, gated by a spike

FPL has no official write API, so applying a Plan means using the endpoints the FPL website uses, signed in as the owner. All writes live in a single applier module, behind a small interface, so a change on FPL's side touches only that module. Whether FPL still allows this sign-in is unproven (reports suggest scripted login has been closed at times), so the first ticket is a time-boxed spike, and the applier is built only if it passes. A manual fallback (a checklist and a direct link) ships in v1 regardless, and becomes the v1 apply if the spike fails.

The T10 implementation keeps all authenticated FPL requests in `fpl_agent.applier`: token
rotation, private team reads, picks writes and the isolated transfer writer. Every approved
write is followed by a `my-team` read-back and comparison to the approved Plan. The observed
`my-team` picks-save shape is covered by the spike. Transfers use a separate endpoint whose
community-documented request shape is not verified by the spike, so `transfers_write_verified`
defaults to false and transfers remain on the manual checklist until an owner-approved live
transfer has been read back identically. Development and evaluation use dry-run mode.

Since #153, Apply is a separate explicit confirmation after Approval (never automatic). The
attempt is recorded in the Run's checkpoint before any write; a restart or uncertain outcome is
resolved only by a `my-team` read-back, and the applier writes only what remains of the Plan.
