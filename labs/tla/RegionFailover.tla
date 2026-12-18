--------------------------- MODULE RegionFailover ---------------------------
\* Formal specification of Cross-Region Failover and Witness Quorum Fencing (VER-03).
\*
\* Models an Active-Standby dual-region architecture (us_east, us_west) paired
\* with an independent third-site Witness. Under cross-region network partition,
\* toggle UseWitnessQuorum to contrast:
\*   - FALSE (Buggy): Standby blindly promotes locally after losing cross-region
\*                    heartbeats, causing dual-active split-brain.
\*   - TRUE  (Fixed): Promotion requires an exclusive monotonic epoch lease from
\*                    the Witness, and any region losing Witness connectivity
\*                    must self-fence before Witness grants the next epoch.

EXTENDS Naturals, FiniteSets

CONSTANTS
    MaxEpoch,           \* Maximum Witness epoch modeled
    UseWitnessQuorum    \* Guard: require Witness quorum epoch and self-fencing

Regions == {"us_east", "us_west"}

VARIABLES
    regState,           \* [Regions -> {"Active", "Standby", "Fenced"}]
    regEpoch,           \* [Regions -> 1..MaxEpoch]
    regLinkUp,          \* BOOLEAN (inter-region replication & heartbeat link)
    witReach,           \* [Regions -> BOOLEAN] (region can reach Witness)
    peerLost,           \* [Regions -> BOOLEAN] (region suspects peer down)
    failoverReq,        \* [Regions -> BOOLEAN] (standby initiated failover)
    witnessEpoch,       \* 1..MaxEpoch (monotonic epoch held by Witness)
    witnessOwner,       \* Regions \cup {"none"}
    leaseExpired        \* BOOLEAN (old owner lease expired after fencing)

vars == <<
    regState, regEpoch, regLinkUp, witReach, peerLost,
    failoverReq, witnessEpoch, witnessOwner, leaseExpired
>>

TypeOK ==
    /\ regState \in [Regions -> {"Active", "Standby", "Fenced"}]
    /\ regEpoch \in [Regions -> 1..MaxEpoch]
    /\ regLinkUp \in BOOLEAN
    /\ witReach \in [Regions -> BOOLEAN]
    /\ peerLost \in [Regions -> BOOLEAN]
    /\ failoverReq \in [Regions -> BOOLEAN]
    /\ witnessEpoch \in 1..MaxEpoch
    /\ witnessOwner \in Regions \cup {"none"}
    /\ leaseExpired \in BOOLEAN

Init ==
    /\ regState = [r \in Regions |-> IF r = "us_east" THEN "Active" ELSE "Standby"]
    /\ regEpoch = [r \in Regions |-> 1]
    /\ regLinkUp = TRUE
    /\ witReach = [r \in Regions |-> TRUE]
    /\ peerLost = [r \in Regions |-> FALSE]
    /\ failoverReq = [r \in Regions |-> FALSE]
    /\ witnessEpoch = 1
    /\ witnessOwner = "us_east"
    /\ leaseExpired = FALSE

\* Cross-region fiber cut partitions us_east and us_west from each other.
PartitionRegions ==
    /\ regLinkUp
    /\ regLinkUp' = FALSE
    /\ UNCHANGED <<regState, regEpoch, witReach, peerLost, failoverReq,
                   witnessEpoch, witnessOwner, leaseExpired>>

\* Cross-region link heals.
HealRegions ==
    /\ ~regLinkUp
    /\ regLinkUp' = TRUE
    /\ peerLost' = [r \in Regions |-> FALSE]
    /\ UNCHANGED <<regState, regEpoch, witReach, failoverReq,
                   witnessEpoch, witnessOwner, leaseExpired>>

\* Network fault isolates a single region from the external Witness.
CutWitnessLink(r) ==
    /\ witReach[r]
    /\ witReach' = [witReach EXCEPT ![r] = FALSE]
    /\ UNCHANGED <<regState, regEpoch, regLinkUp, peerLost, failoverReq,
                   witnessEpoch, witnessOwner, leaseExpired>>

\* Witness link for region r recovers.
HealWitnessLink(r) ==
    /\ ~witReach[r]
    /\ witReach' = [witReach EXCEPT ![r] = TRUE]
    /\ UNCHANGED <<regState, regEpoch, regLinkUp, peerLost, failoverReq,
                   witnessEpoch, witnessOwner, leaseExpired>>

\* Standby observes heartbeat timeout across the severed inter-region link.
DetectPeerLoss(r) ==
    /\ ~regLinkUp
    /\ regState[r] = "Standby"
    /\ ~peerLost[r]
    /\ peerLost' = [peerLost EXCEPT ![r] = TRUE]
    /\ UNCHANGED <<regState, regEpoch, regLinkUp, witReach, failoverReq,
                   witnessEpoch, witnessOwner, leaseExpired>>

\* Standby enters failover request workflow.
RequestFailover(r) ==
    /\ peerLost[r]
    /\ regState[r] = "Standby"
    /\ ~failoverReq[r]
    /\ failoverReq' = [failoverReq EXCEPT ![r] = TRUE]
    /\ UNCHANGED <<regState, regEpoch, regLinkUp, witReach, peerLost,
                   witnessEpoch, witnessOwner, leaseExpired>>

\* Active region that lost Witness connectivity must self-fence (stop serving writes).
SelfFence(r) ==
    /\ regState[r] = "Active"
    /\ ~witReach[r]
    /\ regState' = [regState EXCEPT ![r] = "Fenced"]
    /\ leaseExpired' = IF witnessOwner = r THEN TRUE ELSE leaseExpired
    /\ UNCHANGED <<regEpoch, regLinkUp, witReach, peerLost, failoverReq,
                   witnessEpoch, witnessOwner>>

\* Witness revokes expired owner lease once the old active region has fenced.
WitnessRevoke ==
    /\ leaseExpired
    /\ witnessOwner \in Regions
    /\ regState[witnessOwner] # "Active"
    /\ witnessOwner' = "none"
    /\ UNCHANGED <<regState, regEpoch, regLinkUp, witReach, peerLost,
                   failoverReq, witnessEpoch, leaseExpired>>

\* Witness grants an exclusive new epoch lease to a reachable candidate region.
WitnessGrant(r) ==
    /\ failoverReq[r]
    /\ witReach[r]
    /\ witnessOwner = "none"
    /\ witnessEpoch < MaxEpoch
    /\ witnessEpoch' = witnessEpoch + 1
    /\ witnessOwner' = r
    /\ leaseExpired' = FALSE
    /\ regEpoch' = [regEpoch EXCEPT ![r] = witnessEpoch + 1]
    /\ UNCHANGED <<regState, regLinkUp, witReach, peerLost, failoverReq>>

\* Region promotes to Active.
\* Guard (UseWitnessQuorum): must hold current Witness lease at witnessEpoch.
PromoteRegion(r) ==
    /\ failoverReq[r]
    /\ regState[r] = "Standby"
    /\ (UseWitnessQuorum =>
            /\ witnessOwner = r
            /\ ~leaseExpired
            /\ regEpoch[r] = witnessEpoch)
    /\ regState' = [regState EXCEPT ![r] = "Active"]
    /\ failoverReq' = [failoverReq EXCEPT ![r] = FALSE]
    /\ UNCHANGED <<regEpoch, regLinkUp, witReach, peerLost,
                   witnessEpoch, witnessOwner, leaseExpired>>

\* Fenced region rejoins as Standby once links heal.
RejoinAsStandby(r) ==
    /\ regState[r] = "Fenced"
    /\ witReach[r]
    /\ regState' = [regState EXCEPT ![r] = "Standby"]
    /\ UNCHANGED <<regEpoch, regLinkUp, witReach, peerLost, failoverReq,
                   witnessEpoch, witnessOwner, leaseExpired>>

Next ==
    \/ PartitionRegions
    \/ HealRegions
    \/ WitnessRevoke
    \/ \E r \in Regions :
        \/ CutWitnessLink(r)
        \/ HealWitnessLink(r)
        \/ DetectPeerLoss(r)
        \/ RequestFailover(r)
        \/ SelfFence(r)
        \/ WitnessGrant(r)
        \/ PromoteRegion(r)
        \/ RejoinAsStandby(r)

Spec == Init /\ [][Next]_vars

\* Safety invariant: at most one region is Active at any time.
SingleActiveRegion ==
    Cardinality({r \in Regions : regState[r] = "Active"}) <= 1

=============================================================================
