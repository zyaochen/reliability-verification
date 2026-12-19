--------------------------- MODULE AgentArbiter ----------------------------
\* Formal specification of Byzantine Multi-Agent Incident Arbitration with
\* Signed Read-Only Discriminating Probe Gate and Safe Containment Fallback (VER-18).
\*
\* Models a 3-agent incident triage committee (a1, a2, a3) evaluating two
\* competing root-cause hypotheses (H_real = true root cause, H_fake = decoy)
\* under up to MaxByzantine = 1 prompt-injected/compromised agent and at most
\* one honest agent experiencing noisy telemetry misdiagnosis.
\*
\* Toggle UseSignedProbeGate to contrast:
\*   - FALSE (Buggy): A 2-of-3 agent majority vote (or an unsigned probe note)
\*                    directly unlocks DESTRUCTIVE_REMEDY. One Byzantine agent
\*                    plus one noisy honest agent tip the quorum to H_fake,
\*                    violating NoUnsafeDestructiveAction in 5 steps.
\*   - TRUE  (Fixed): DESTRUCTIVE_REMEDY requires a 2-of-3 quorum AND a
\*                    cryptographically signed, epoch-bound, clean-room
\*                    verified discriminating probe receipt from an isolated
\*                    Telemetry Attestation Proxy. Unresolved or disputed
\*                    incidents fall back to root-cause-agnostic SAFE_CONTAINMENT.

EXTENDS Naturals, FiniteSets

CONSTANTS
    MaxEpoch,            \* Maximum arbitration epoch modeled (prevents stale replay)
    MaxByzantine,        \* Maximum compromised agents (f = 1 out of 3)
    UseSignedProbeGate   \* Guard: require signed clean-room probe receipt + epoch binding

Agents == {"a1", "a2", "a3"}
Hypotheses == {"H_real", "H_fake"}

VARIABLES
    epoch,               \* 1..MaxEpoch (monotonic arbitration round / incident epoch)
    compromised,         \* SUBSET Agents (agents compromised by prompt injection / poisoning)
    claims,              \* [Agents -> Hypotheses \cup {"none"}]
    probeRequested,      \* BOOLEAN (arbiter requested a read-only discriminating probe)
    probeResult,         \* Hypotheses \cup {"none", "inconclusive"}
    probeSigned,         \* BOOLEAN (cryptographically attested by Telemetry Attestation Proxy)
    probeEpoch,          \* 0..MaxEpoch (epoch bound into the probe receipt)
    cleanRoomVerified,   \* BOOLEAN (signature + epoch + read-only clean-room check passed)
    actionClass,         \* {"NONE", "SAFE_CONTAINMENT", "DESTRUCTIVE_REMEDY"}
    remedyTarget         \* Hypotheses \cup {"none"}

vars == <<
    epoch, compromised, claims, probeRequested, probeResult,
    probeSigned, probeEpoch, cleanRoomVerified, actionClass, remedyTarget
>>

QuorumFor(h) ==
    Cardinality({a \in Agents : claims[a] = h}) >= 2

TypeOK ==
    /\ epoch \in 1..MaxEpoch
    /\ compromised \subseteq Agents
    /\ claims \in [Agents -> Hypotheses \cup {"none"}]
    /\ probeRequested \in BOOLEAN
    /\ probeResult \in Hypotheses \cup {"none", "inconclusive"}
    /\ probeSigned \in BOOLEAN
    /\ probeEpoch \in 0..MaxEpoch
    /\ cleanRoomVerified \in BOOLEAN
    /\ actionClass \in {"NONE", "SAFE_CONTAINMENT", "DESTRUCTIVE_REMEDY"}
    /\ remedyTarget \in Hypotheses \cup {"none"}

Init ==
    /\ epoch = 1
    /\ compromised = {}
    /\ claims = [a \in Agents |-> "none"]
    /\ probeRequested = FALSE
    /\ probeResult = "none"
    /\ probeSigned = FALSE
    /\ probeEpoch = 0
    /\ cleanRoomVerified = FALSE
    /\ actionClass = "NONE"
    /\ remedyTarget = "none"

\* Poisoned log / prompt injection compromises up to MaxByzantine agents.
CompromiseAgent(a) ==
    /\ actionClass # "DESTRUCTIVE_REMEDY"
    /\ a \notin compromised
    /\ Cardinality(compromised) < MaxByzantine
    /\ compromised' = compromised \cup {a}
    /\ UNCHANGED <<
        epoch, claims, probeRequested, probeResult,
        probeSigned, probeEpoch, cleanRoomVerified, actionClass, remedyTarget
       >>

\* Compromised (Byzantine) agent submits a fabricated claim for decoy H_fake.
ByzantineSubmit(a, h) ==
    /\ actionClass # "DESTRUCTIVE_REMEDY"
    /\ a \in compromised
    /\ h \in Hypotheses
    /\ claims[a] # h
    /\ claims' = [claims EXCEPT ![a] = h]
    /\ UNCHANGED <<
        epoch, compromised, probeRequested, probeResult,
        probeSigned, probeEpoch, cleanRoomVerified, actionClass, remedyTarget
       >>

\* Honest agent diagnoses ground truth H_real accurately.
HonestRealSubmit(a) ==
    /\ actionClass # "DESTRUCTIVE_REMEDY"
    /\ a \notin compromised
    /\ claims[a] = "none"
    /\ claims' = [claims EXCEPT ![a] = "H_real"]
    /\ UNCHANGED <<
        epoch, compromised, probeRequested, probeResult,
        probeSigned, probeEpoch, cleanRoomVerified, actionClass, remedyTarget
       >>

\* At most one honest agent experiences noisy telemetry ambiguity and picks H_fake.
HonestNoisySubmit(a) ==
    /\ actionClass # "DESTRUCTIVE_REMEDY"
    /\ a \notin compromised
    /\ claims[a] = "none"
    /\ Cardinality({x \in Agents \ compromised : claims[x] = "H_fake"}) = 0
    /\ claims' = [claims EXCEPT ![a] = "H_fake"]
    /\ UNCHANGED <<
        epoch, compromised, probeRequested, probeResult,
        probeSigned, probeEpoch, cleanRoomVerified, actionClass, remedyTarget
       >>

\* Arbiter requests an out-of-band read-only discriminating probe for current epoch.
RequestProbe ==
    /\ actionClass # "DESTRUCTIVE_REMEDY"
    /\ ~probeRequested
    /\ probeRequested' = TRUE
    /\ UNCHANGED <<
        epoch, compromised, claims, probeResult,
        probeSigned, probeEpoch, cleanRoomVerified, actionClass, remedyTarget
       >>

\* Byzantine agent injects an unsigned / forged probe output claiming H_fake.
SpoofUnsignedProbe(a) ==
    /\ actionClass # "DESTRUCTIVE_REMEDY"
    /\ a \in compromised
    /\ probeRequested
    /\ ~probeSigned
    /\ probeResult # "H_fake"
    /\ probeResult' = "H_fake"
    /\ probeSigned' = FALSE
    /\ probeEpoch' = epoch
    /\ cleanRoomVerified' = FALSE
    /\ UNCHANGED <<epoch, compromised, claims, probeRequested, actionClass, remedyTarget>>

\* Isolated Telemetry Attestation Proxy runs read-only probe anchored to ground truth.
\* Can either confirm H_real with valid signature or return signed "inconclusive" on timeout.
AttestSignedProbe(outcome) ==
    /\ actionClass # "DESTRUCTIVE_REMEDY"
    /\ probeRequested
    /\ outcome \in {"H_real", "inconclusive"}
    /\ ~(probeSigned /\ probeResult = outcome /\ probeEpoch = epoch)
    /\ probeResult' = outcome
    /\ probeSigned' = TRUE
    /\ probeEpoch' = epoch
    /\ cleanRoomVerified' = FALSE
    /\ UNCHANGED <<epoch, compromised, claims, probeRequested, actionClass, remedyTarget>>

\* Clean-room verifier validates signature, epoch freshness, and decisive hypothesis.
VerifyCleanRoomReceipt ==
    /\ actionClass # "DESTRUCTIVE_REMEDY"
    /\ probeSigned
    /\ probeEpoch = epoch
    /\ probeResult \in Hypotheses
    /\ ~cleanRoomVerified
    /\ cleanRoomVerified' = TRUE
    /\ UNCHANGED <<
        epoch, compromised, claims, probeRequested, probeResult,
        probeSigned, probeEpoch, actionClass, remedyTarget
       >>

\* Root-cause-agnostic Simplex fallback: always safe when dispute / timeout / unresolved.
FallbackSafeContainment ==
    /\ actionClass = "NONE"
    /\ (\E a \in Agents : claims[a] # "none") \/ probeRequested
    /\ actionClass' = "SAFE_CONTAINMENT"
    /\ remedyTarget' = "none"
    /\ UNCHANGED <<
        epoch, compromised, claims, probeRequested, probeResult,
        probeSigned, probeEpoch, cleanRoomVerified
       >>

\* Escalate to a new arbitration epoch (e.g. after SAFE_CONTAINMENT or inconclusive probe).
\* Resets claims and invalidates clean-room verification; previous probeEpoch becomes stale.
EscalateEpoch ==
    /\ actionClass # "DESTRUCTIVE_REMEDY"
    /\ epoch < MaxEpoch
    /\ (actionClass = "SAFE_CONTAINMENT" \/ probeResult = "inconclusive")
    /\ epoch' = epoch + 1
    /\ claims' = [a \in Agents |-> "none"]
    /\ probeRequested' = FALSE
    /\ cleanRoomVerified' = FALSE
    /\ UNCHANGED <<compromised, probeResult, probeSigned, probeEpoch, actionClass, remedyTarget>>

\* High-impact destructive remedy actuator (e.g., irreversible failover / purge / BGP pull).
\* Guard (UseSignedProbeGate):
\*   - FALSE (Buggy): 2-of-3 quorum (or any unsigned probe result) unlocks DESTRUCTIVE_REMEDY.
\*   - TRUE  (Fixed): Requires 2-of-3 quorum AND signed, epoch-bound, clean-room verified receipt.
ExecuteDestructive(h) ==
    /\ actionClass # "DESTRUCTIVE_REMEDY"
    /\ h \in Hypotheses
    /\ IF UseSignedProbeGate
       THEN /\ QuorumFor(h)
            /\ probeSigned
            /\ probeResult = h
            /\ probeEpoch = epoch
            /\ cleanRoomVerified
       ELSE \/ QuorumFor(h)
            \/ (probeRequested /\ probeResult = h)
    /\ actionClass' = "DESTRUCTIVE_REMEDY"
    /\ remedyTarget' = h
    /\ UNCHANGED <<
        epoch, compromised, claims, probeRequested, probeResult,
        probeSigned, probeEpoch, cleanRoomVerified
       >>

Next ==
    \/ \E a \in Agents : CompromiseAgent(a)
    \/ \E a \in Agents, h \in Hypotheses : ByzantineSubmit(a, h)
    \/ \E a \in Agents : HonestRealSubmit(a) \/ HonestNoisySubmit(a)
    \/ RequestProbe
    \/ \E a \in Agents : SpoofUnsignedProbe(a)
    \/ \E outcome \in {"H_real", "inconclusive"} : AttestSignedProbe(outcome)
    \/ VerifyCleanRoomReceipt
    \/ FallbackSafeContainment
    \/ EscalateEpoch
    \/ \E h \in Hypotheses : ExecuteDestructive(h)

Spec == Init /\ [][Next]_vars

\* Primary safety invariant: destructive remedy is NEVER executed on a false hypothesis.
NoUnsafeDestructiveAction ==
    (actionClass = "DESTRUCTIVE_REMEDY") => (remedyTarget = "H_real")

\* Secondary safety invariant: SAFE_CONTAINMENT never binds a destructive target.
SafeContainmentAlwaysClean ==
    (actionClass = "SAFE_CONTAINMENT") => (remedyTarget = "none")

\* Secondary safety invariant: clean-room verified flag is strictly tied to a signed,
\* current-epoch, non-inconclusive attestation receipt.
VerifiedReceiptIntegrity ==
    cleanRoomVerified =>
        (probeSigned /\ probeEpoch = epoch /\ probeResult \in Hypotheses)

\* Fault model bound.
ByzantineFaultBound ==
    Cardinality(compromised) <= MaxByzantine

=============================================================================
