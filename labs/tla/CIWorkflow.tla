----------------------------- MODULE CIWorkflow -----------------------------
\* Formal specification of Spec-to-Code CI Gate & DST Verification (VER-16).
\*
\* Models an engineering release pipeline binding TLA+ protocol specifications,
\* TLC model checking, deterministic simulation testing (DST) seed suites, and
\* production deployments. Toggle EnforceSpecAndDSTGate to contrast:
\*   - FALSE (Buggy): Emergency hotfix merges bypass TLA+ spec alignment or DST
\*                    seed gates, shipping an unverified version to production.
\*   - TRUE  (Fixed): Every merged and deployed revision must match the verified
\*                    spec version and pass both TLC and the DST seed suite.

EXTENDS Naturals

CONSTANTS
    MaxVer,                 \* Maximum protocol/code revision modeled
    EnforceSpecAndDSTGate   \* Guard: block merge/deploy unless spec+TLC+DST green

VARIABLES
    specVer,                \* 1..MaxVer (TLA+ spec revision on branch)
    codeVer,                \* 1..MaxVer (implementation revision on branch)
    codeAligned,            \* BOOLEAN (codeVer matches specVer contract)
    tlcPassedVer,           \* 0..MaxVer (latest specVer verified by TLC)
    dstPassedVer,           \* 0..MaxVer (latest codeVer verified by DST seeds)
    prStatus,               \* {"Clean", "Open", "Approved", "Merged"}
    prodVer,                \* 1..MaxVer (revision currently serving production)
    verifiedReleases        \* SUBSET (1..MaxVer) (revisions verified end-to-end)

vars == <<
    specVer, codeVer, codeAligned, tlcPassedVer, dstPassedVer,
    prStatus, prodVer, verifiedReleases
>>

TypeOK ==
    /\ specVer \in 1..MaxVer
    /\ codeVer \in 1..MaxVer
    /\ codeAligned \in BOOLEAN
    /\ tlcPassedVer \in 0..MaxVer
    /\ dstPassedVer \in 0..MaxVer
    /\ prStatus \in {"Clean", "Open", "Approved", "Merged"}
    /\ prodVer \in 1..MaxVer
    /\ verifiedReleases \subseteq (1..MaxVer)

Init ==
    /\ specVer = 1
    /\ codeVer = 1
    /\ codeAligned = TRUE
    /\ tlcPassedVer = 1
    /\ dstPassedVer = 1
    /\ prStatus = "Clean"
    /\ prodVer = 1
    /\ verifiedReleases = {1}

\* Developer modifies protocol implementation, opening a PR and invalidating alignment.
EditProtocolCode ==
    /\ prStatus \in {"Clean", "Open"}
    /\ codeVer < MaxVer
    /\ codeVer' = codeVer + 1
    /\ codeAligned' = FALSE
    /\ prStatus' = "Open"
    /\ UNCHANGED <<specVer, tlcPassedVer, dstPassedVer, prodVer, verifiedReleases>>

\* Engineer updates TLA+ spec to match the new protocol code revision.
UpdateFormalSpec ==
    /\ prStatus \in {"Open", "Approved"}
    /\ specVer < codeVer
    /\ specVer' = codeVer
    /\ codeAligned' = TRUE
    /\ UNCHANGED <<codeVer, tlcPassedVer, dstPassedVer, prStatus, prodVer, verifiedReleases>>

\* CI runs TLC on the current TLA+ spec revision.
RunTLCGate ==
    /\ prStatus \in {"Open", "Approved"}
    /\ tlcPassedVer < specVer
    /\ tlcPassedVer' = specVer
    /\ UNCHANGED <<specVer, codeVer, codeAligned, dstPassedVer, prStatus, prodVer, verifiedReleases>>

\* CI runs deterministic simulation (DST) seed corpus against the current code revision.
RunDSTGate ==
    /\ prStatus \in {"Open", "Approved"}
    /\ dstPassedVer < codeVer
    /\ dstPassedVer' = codeVer
    /\ UNCHANGED <<specVer, codeVer, codeAligned, tlcPassedVer, prStatus, prodVer, verifiedReleases>>

\* Reviewer approves the open PR.
ApprovePR ==
    /\ prStatus = "Open"
    /\ prStatus' = "Approved"
    /\ UNCHANGED <<specVer, codeVer, codeAligned, tlcPassedVer, dstPassedVer, prodVer, verifiedReleases>>

\* Standard gated merge: requires alignment + TLC green + DST green.
VerifiedMerge ==
    /\ prStatus = "Approved"
    /\ codeAligned
    /\ tlcPassedVer = specVer
    /\ dstPassedVer = codeVer
    /\ prStatus' = "Merged"
    /\ verifiedReleases' = verifiedReleases \cup {codeVer}
    /\ UNCHANGED <<specVer, codeVer, codeAligned, tlcPassedVer, dstPassedVer, prodVer>>

\* Emergency hotfix merge bypassing formal/DST gates (only possible when guard disabled).
HotfixBypassMerge ==
    /\ ~EnforceSpecAndDSTGate
    /\ prStatus = "Approved"
    /\ ~(codeAligned /\ tlcPassedVer = specVer /\ dstPassedVer = codeVer)
    /\ prStatus' = "Merged"
    /\ UNCHANGED <<specVer, codeVer, codeAligned, tlcPassedVer, dstPassedVer, prodVer, verifiedReleases>>

\* Release pipeline deploys the merged revision to production.
DeployToProd ==
    /\ prStatus = "Merged"
    /\ prodVer' = codeVer
    /\ prStatus' = "Clean"
    /\ UNCHANGED <<specVer, codeVer, codeAligned, tlcPassedVer, dstPassedVer, verifiedReleases>>

\* Operator rolls production back to an earlier verified revision.
RollbackProd(v) ==
    /\ v \in verifiedReleases
    /\ v < prodVer
    /\ prodVer' = v
    /\ UNCHANGED <<specVer, codeVer, codeAligned, tlcPassedVer, dstPassedVer, prStatus, verifiedReleases>>

Next ==
    \/ EditProtocolCode
    \/ UpdateFormalSpec
    \/ RunTLCGate
    \/ RunDSTGate
    \/ ApprovePR
    \/ VerifiedMerge
    \/ HotfixBypassMerge
    \/ DeployToProd
    \/ \E v \in 1..MaxVer : RollbackProd(v)

Spec == Init /\ [][Next]_vars

\* Safety invariant: production never runs a revision missing spec/TLC/DST verification.
NoUnverifiedRelease ==
    prodVer \in verifiedReleases

=============================================================================
