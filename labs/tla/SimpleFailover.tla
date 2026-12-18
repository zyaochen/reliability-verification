--------------------------- MODULE SimpleFailover ---------------------------
\* Formal specification of Primary-Standby Failover with Quorum Epoch Leases (VER-01).
\*
\* Models a 3-node primary-standby cluster where heartbeat delays can trigger
\* false failure suspicion on standbys. Toggle UseQuorumEpoch to contrast:
\*   - FALSE (Buggy): Standbys promote locally after heartbeat timeout without
\*                    revoking the old primary's lease, creating dual leaders.
\*   - TRUE  (Fixed): Promotion requires acquiring a monotonically increasing
\*                    coordinator epoch lease after the old lease is revoked.

EXTENDS Naturals, FiniteSets

CONSTANTS
    MaxEpoch,           \* Maximum coordinator epoch modeled
    UseQuorumEpoch      \* Guard: require coordinator epoch lease before promotion

Nodes == {"n1", "n2", "n3"}

VARIABLES
    role,               \* [Nodes -> {"Leader", "Standby"}]
    serving,            \* [Nodes -> BOOLEAN] (actively accepting primary writes)
    epoch,              \* [Nodes -> 1..MaxEpoch]
    hbDelayed,          \* BOOLEAN (heartbeat path temporarily stalled)
    suspected,          \* SUBSET Nodes (standbys observing heartbeat timeout)
    candidate,          \* SUBSET Nodes (standbys attempting promotion)
    coordEpoch,         \* 1..MaxEpoch (monotonic epoch issued by coordinator)
    leaseOwner,         \* Nodes \cup {"none"}
    leaseActive         \* BOOLEAN (whether current coordinator lease is live)

vars == <<
    role, serving, epoch, hbDelayed, suspected, candidate,
    coordEpoch, leaseOwner, leaseActive
>>

TypeOK ==
    /\ role \in [Nodes -> {"Leader", "Standby"}]
    /\ serving \in [Nodes -> BOOLEAN]
    /\ epoch \in [Nodes -> 1..MaxEpoch]
    /\ hbDelayed \in BOOLEAN
    /\ suspected \subseteq Nodes
    /\ candidate \subseteq Nodes
    /\ coordEpoch \in 1..MaxEpoch
    /\ leaseOwner \in Nodes \cup {"none"}
    /\ leaseActive \in BOOLEAN

Init ==
    /\ role = [n \in Nodes |-> IF n = "n1" THEN "Leader" ELSE "Standby"]
    /\ serving = [n \in Nodes |-> n = "n1"]
    /\ epoch = [n \in Nodes |-> 1]
    /\ hbDelayed = FALSE
    /\ suspected = {}
    /\ candidate = {}
    /\ coordEpoch = 1
    /\ leaseOwner = "n1"
    /\ leaseActive = TRUE

\* Transient network jitter or GC pause delays heartbeats from current leader.
HeartbeatStall ==
    /\ ~hbDelayed
    /\ \E n \in Nodes : serving[n]
    /\ hbDelayed' = TRUE
    /\ UNCHANGED <<role, serving, epoch, suspected, candidate, coordEpoch, leaseOwner, leaseActive>>

\* Heartbeat path recovers and clears false suspicion on standbys.
HeartbeatRecover ==
    /\ hbDelayed
    /\ hbDelayed' = FALSE
    /\ suspected' = {}
    /\ UNCHANGED <<role, serving, epoch, candidate, coordEpoch, leaseOwner, leaseActive>>

\* A standby detects missed heartbeats during a stall.
DetectTimeout(n) ==
    /\ hbDelayed
    /\ role[n] = "Standby"
    /\ n \notin suspected
    /\ suspected' = suspected \cup {n}
    /\ UNCHANGED <<role, serving, epoch, hbDelayed, candidate, coordEpoch, leaseOwner, leaseActive>>

\* A standby that observed timeout enters candidacy for failover.
StartFailover(n) ==
    /\ n \in suspected
    /\ role[n] = "Standby"
    /\ n \notin candidate
    /\ candidate' = candidate \cup {n}
    /\ UNCHANGED <<role, serving, epoch, hbDelayed, suspected, coordEpoch, leaseOwner, leaseActive>>

\* Current lease expires or is revoked: old owner must stop serving and step down.
LeaseExpire ==
    /\ leaseActive
    /\ leaseOwner \in Nodes
    /\ leaseActive' = FALSE
    /\ serving' = [serving EXCEPT ![leaseOwner] = FALSE]
    /\ role' = [role EXCEPT ![leaseOwner] = "Standby"]
    /\ leaseOwner' = "none"
    /\ UNCHANGED <<epoch, hbDelayed, suspected, candidate, coordEpoch>>

\* Coordinator grants an exclusive new epoch lease to a candidate once old lease ended.
GrantEpochLease(n) ==
    /\ ~leaseActive
    /\ leaseOwner = "none"
    /\ n \in candidate
    /\ coordEpoch < MaxEpoch
    /\ coordEpoch' = coordEpoch + 1
    /\ leaseOwner' = n
    /\ leaseActive' = TRUE
    /\ epoch' = [epoch EXCEPT ![n] = coordEpoch + 1]
    /\ UNCHANGED <<role, serving, hbDelayed, suspected, candidate>>

\* Candidate promotes to Leader and begins serving primary writes.
\* Guard (UseQuorumEpoch): must hold the active coordinator lease at coordEpoch.
PromoteLeader(n) ==
    /\ n \in candidate
    /\ role[n] = "Standby"
    /\ (UseQuorumEpoch =>
            /\ leaseActive
            /\ leaseOwner = n
            /\ epoch[n] = coordEpoch)
    /\ role' = [role EXCEPT ![n] = "Leader"]
    /\ serving' = [serving EXCEPT ![n] = TRUE]
    /\ candidate' = candidate \ {n}
    /\ suspected' = suspected \ {n}
    /\ UNCHANGED <<epoch, hbDelayed, coordEpoch, leaseOwner, leaseActive>>

\* Graceful demotion of an active leader (planned maintenance or drain).
VoluntaryStepDown(n) ==
    /\ role[n] = "Leader"
    /\ serving[n]
    /\ role' = [role EXCEPT ![n] = "Standby"]
    /\ serving' = [serving EXCEPT ![n] = FALSE]
    /\ leaseActive' = IF leaseOwner = n THEN FALSE ELSE leaseActive
    /\ leaseOwner' = IF leaseOwner = n THEN "none" ELSE leaseOwner
    /\ UNCHANGED <<epoch, hbDelayed, suspected, candidate, coordEpoch>>

Next ==
    \/ HeartbeatStall
    \/ HeartbeatRecover
    \/ LeaseExpire
    \/ \E n \in Nodes :
        \/ DetectTimeout(n)
        \/ StartFailover(n)
        \/ GrantEpochLease(n)
        \/ PromoteLeader(n)
        \/ VoluntaryStepDown(n)

Spec == Init /\ [][Next]_vars

\* Safety invariant: at most one node actively serves primary traffic at any instant.
SingleLeaderSafety ==
    Cardinality({n \in Nodes : serving[n]}) <= 1

=============================================================================
