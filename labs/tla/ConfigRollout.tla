--------------------------- MODULE ConfigRollout ---------------------------
\* Formal specification of Global Config Rollout & Poison-Pill Canary Gate (VER-06).
\*
\* Models a control plane pushing monotonic configuration versions (which may
\* contain a latent poison-pill crash bug) across 4 cells: 1 canary + 3 fleet.
\* Toggle EnableCanaryGate to contrast:
\*   - FALSE (Buggy): Control plane pushes unverified versions straight to fleet
\*                    cells, crashing a majority of cells (global outage).
\*   - TRUE  (Fixed): Every new version must bake and pass health verification on
\*                    the canary cell before any production fleet cell receives it;
\*                    poison pills are halted at canary and rolled back.

EXTENDS Naturals, FiniteSets

CONSTANTS
    MaxVer,             \* Maximum configuration version modeled
    EnableCanaryGate    \* Guard: enforce canary health gate before fleet push

FleetCells == {"cell_a", "cell_b", "cell_c"}
Cells == {"canary"} \cup FleetCells

VARIABLES
    targetVer,          \* 1..MaxVer (latest published config version)
    lastGoodVer,        \* 1..MaxVer (most recent verified healthy version)
    verKind,            \* [1..MaxVer -> {"Good", "Poison"}]
    rolloutPhase,       \* {"Idle", "Staged", "Rolling", "Halted"}
    canaryPassed,       \* BOOLEAN (canary passed health check on targetVer)
    cellVer,            \* [Cells -> 1..MaxVer]
    cellHealth          \* [Cells -> {"Healthy", "Crashed"}]

vars == <<
    targetVer, lastGoodVer, verKind, rolloutPhase,
    canaryPassed, cellVer, cellHealth
>>

HealthyCells == {c \in Cells : cellHealth[c] = "Healthy"}

TypeOK ==
    /\ targetVer \in 1..MaxVer
    /\ lastGoodVer \in 1..MaxVer
    /\ verKind \in [1..MaxVer -> {"Good", "Poison"}]
    /\ rolloutPhase \in {"Idle", "Staged", "Rolling", "Halted"}
    /\ canaryPassed \in BOOLEAN
    /\ cellVer \in [Cells -> 1..MaxVer]
    /\ cellHealth \in [Cells -> {"Healthy", "Crashed"}]

Init ==
    /\ targetVer = 1
    /\ lastGoodVer = 1
    /\ verKind = [v \in 1..MaxVer |-> "Good"]
    /\ rolloutPhase = "Idle"
    /\ canaryPassed = TRUE
    /\ cellVer = [c \in Cells |-> 1]
    /\ cellHealth = [c \in Cells |-> "Healthy"]

\* Operator publishes a new monotonic config version (may be Good or Poison).
PublishConfig(kind) ==
    /\ rolloutPhase = "Idle"
    /\ targetVer < MaxVer
    /\ kind \in {"Good", "Poison"}
    /\ LET nextV == targetVer + 1
       IN  /\ targetVer' = nextV
           /\ verKind' = [verKind EXCEPT ![nextV] = kind]
           /\ rolloutPhase' = "Staged"
           /\ canaryPassed' = FALSE
    /\ UNCHANGED <<lastGoodVer, cellVer, cellHealth>>

\* Control plane opens rollout wave for targetVer.
StartRollout ==
    /\ rolloutPhase = "Staged"
    /\ rolloutPhase' = "Rolling"
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, canaryPassed, cellVer, cellHealth>>

\* Control plane pushes targetVer to the canary cell.
PushCanary ==
    /\ rolloutPhase = "Rolling"
    /\ cellVer["canary"] < targetVer
    /\ cellVer' = [cellVer EXCEPT !["canary"] = targetVer]
    /\ cellHealth' = [
           cellHealth EXCEPT !["canary"] =
               IF verKind[targetVer] = "Poison" THEN "Crashed" ELSE "Healthy"
       ]
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, rolloutPhase, canaryPassed>>

\* Canary health probe passes when canary runs targetVer and stays Healthy.
ApproveCanary ==
    /\ rolloutPhase = "Rolling"
    /\ ~canaryPassed
    /\ cellVer["canary"] = targetVer
    /\ cellHealth["canary"] = "Healthy"
    /\ canaryPassed' = TRUE
    /\ lastGoodVer' = targetVer
    /\ UNCHANGED <<targetVer, verKind, rolloutPhase, cellVer, cellHealth>>

\* Canary health probe detects crash and halts rollout for rollback.
HaltOnCanaryFail ==
    /\ rolloutPhase = "Rolling"
    /\ cellVer["canary"] = targetVer
    /\ cellHealth["canary"] = "Crashed"
    /\ rolloutPhase' = "Halted"
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, canaryPassed, cellVer, cellHealth>>

\* Control plane pushes targetVer to a production fleet cell.
\* Guard (EnableCanaryGate): fleet cells blocked until canaryPassed = TRUE.
PushFleetCell(c) ==
    /\ c \in FleetCells
    /\ rolloutPhase = "Rolling"
    /\ cellVer[c] < targetVer
    /\ (EnableCanaryGate => canaryPassed)
    /\ cellVer' = [cellVer EXCEPT ![c] = targetVer]
    /\ cellHealth' = [
           cellHealth EXCEPT ![c] =
               IF verKind[targetVer] = "Poison" THEN "Crashed" ELSE "Healthy"
       ]
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, rolloutPhase, canaryPassed>>

\* Roll back a crashed cell to lastGoodVer when rollout is halted.
RollbackCell(c) ==
    /\ rolloutPhase = "Halted"
    /\ cellHealth[c] = "Crashed"
    /\ cellVer' = [cellVer EXCEPT ![c] = lastGoodVer]
    /\ cellHealth' = [cellHealth EXCEPT ![c] = "Healthy"]
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, rolloutPhase, canaryPassed>>

\* Complete rollout wave once all cells are healthy (either rolled forward or rolled back).
FinishWave ==
    /\ rolloutPhase \in {"Rolling", "Halted"}
    /\ \A c \in Cells : cellHealth[c] = "Healthy"
    /\ (rolloutPhase = "Rolling" => \A c \in Cells : cellVer[c] = targetVer)
    /\ rolloutPhase' = "Idle"
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, canaryPassed, cellVer, cellHealth>>

Next ==
    \/ \E k \in {"Good", "Poison"} : PublishConfig(k)
    \/ StartRollout
    \/ PushCanary
    \/ ApproveCanary
    \/ HaltOnCanaryFail
    \/ FinishWave
    \/ \E c \in FleetCells : PushFleetCell(c)
    \/ \E c \in Cells : RollbackCell(c)

Spec == Init /\ [][Next]_vars

\* Safety invariant: strict majority (at least 3 of 4 cells) remains healthy at all times.
NoGlobalOutage ==
    Cardinality(HealthyCells) >= 3

=============================================================================
