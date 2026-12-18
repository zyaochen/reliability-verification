-------------------------- MODULE SagaCompensation --------------------------
\* Formal specification of a 2-Step Order Saga with Crash Recovery (VER-05).
\*
\* Models an orchestrator coordinating Step 1 (ChargePayment) and Step 2
\* (ReserveInventory), with reverse compensation (RefundPayment) on failure.
\* Crucially models the real crash window *between* downstream RPC execution
\* and orchestrator WAL commit. Toggle EnableIdempotentLog to contrast:
\*   - FALSE (Buggy): Crash loses volatile progress and retries without
\*                    idempotency keys, causing duplicate charges or unbalanced
\*                    terminal outcomes.
\*   - TRUE  (Fixed): Durable write-ahead progress log + service-side idempotency
\*                    keys guarantee exact-once effects and ordered compensation.

EXTENDS Naturals

CONSTANTS
    MaxCrashes,          \* Maximum orchestrator crash/restart cycles modeled
    MaxOps,              \* Bound on side-effect counters for finite state space
    EnableIdempotentLog  \* Guard: durable WAL + idempotency keys on retries

OrchStates == {
    "Init", "ChargeSent", "ChargeDone",
    "ReserveSent", "ReserveDone", "CompSent", "CompDone",
    "Crashed", "Finished"
}

PendingAcks == {"none", "ChargeAck", "ReserveAck", "ReserveFailAck", "RefundAck"}
LogEntries == {"ChargeLogged", "ReserveLogged", "ReserveFailed", "RefundLogged"}
IdemTokens == {"charge_key", "reserve_key", "refund_key"}

VARIABLES
    sagaStatus,          \* {"Running", "Compensating", "Committed", "Aborted"}
    orchStep,            \* OrchStates (orchestrator volatile in-memory state)
    pendingAck,          \* PendingAcks (RPC reply in flight before WAL commit)
    durableLog,          \* SUBSET LogEntries (durable WAL when guard enabled)
    idemStore,           \* SUBSET IdemTokens (downstream idempotency table)
    chargeCount,         \* 0..MaxOps (actual payment charges executed)
    refundCount,         \* 0..MaxOps (actual payment refunds executed)
    invReserved,         \* 0..MaxOps (actual inventory reservations executed)
    crashes              \* 0..MaxCrashes

vars == <<
    sagaStatus, orchStep, pendingAck, durableLog, idemStore,
    chargeCount, refundCount, invReserved, crashes
>>

TypeOK ==
    /\ sagaStatus \in {"Running", "Compensating", "Committed", "Aborted"}
    /\ orchStep \in OrchStates
    /\ pendingAck \in PendingAcks
    /\ durableLog \subseteq LogEntries
    /\ idemStore \subseteq IdemTokens
    /\ chargeCount \in 0..MaxOps
    /\ refundCount \in 0..MaxOps
    /\ invReserved \in 0..MaxOps
    /\ crashes \in 0..MaxCrashes

Init ==
    /\ sagaStatus = "Running"
    /\ orchStep = "Init"
    /\ pendingAck = "none"
    /\ durableLog = {}
    /\ idemStore = {}
    /\ chargeCount = 0
    /\ refundCount = 0
    /\ invReserved = 0
    /\ crashes = 0

\* Step 1a: Orchestrator dispatches ChargePayment RPC.
SendCharge ==
    /\ sagaStatus = "Running"
    /\ orchStep = "Init"
    /\ pendingAck = "none"
    /\ orchStep' = "ChargeSent"
    /\ UNCHANGED <<sagaStatus, pendingAck, durableLog, idemStore,
                   chargeCount, refundCount, invReserved, crashes>>

\* Step 1b: Payment service executes charge (deduped if EnableIdempotentLog) and replies.
ExecCharge ==
    /\ orchStep = "ChargeSent"
    /\ pendingAck = "none"
    /\ chargeCount < MaxOps
    /\ IF EnableIdempotentLog /\ "charge_key" \in idemStore
       THEN UNCHANGED <<chargeCount, idemStore>>
       ELSE /\ chargeCount' = chargeCount + 1
            /\ idemStore' = IF EnableIdempotentLog
                            THEN idemStore \cup {"charge_key"}
                            ELSE idemStore
    /\ pendingAck' = "ChargeAck"
    /\ UNCHANGED <<sagaStatus, orchStep, durableLog, refundCount, invReserved, crashes>>

\* Step 1c: Orchestrator receives ChargeAck and persists progress to durable WAL.
AckCharge ==
    /\ orchStep = "ChargeSent"
    /\ pendingAck = "ChargeAck"
    /\ pendingAck' = "none"
    /\ orchStep' = "ChargeDone"
    /\ durableLog' = IF EnableIdempotentLog
                     THEN durableLog \cup {"ChargeLogged"}
                     ELSE durableLog
    /\ UNCHANGED <<sagaStatus, idemStore, chargeCount, refundCount, invReserved, crashes>>

\* Step 2a: Orchestrator dispatches ReserveInventory RPC.
SendReserve ==
    /\ sagaStatus = "Running"
    /\ orchStep = "ChargeDone"
    /\ pendingAck = "none"
    /\ orchStep' = "ReserveSent"
    /\ UNCHANGED <<sagaStatus, pendingAck, durableLog, idemStore,
                   chargeCount, refundCount, invReserved, crashes>>

\* Step 2b (success): Inventory service reserves stock and replies.
ExecReserveSuccess ==
    /\ orchStep = "ReserveSent"
    /\ pendingAck = "none"
    /\ invReserved < MaxOps
    /\ IF EnableIdempotentLog /\ "reserve_key" \in idemStore
       THEN UNCHANGED <<invReserved, idemStore>>
       ELSE /\ invReserved' = invReserved + 1
            /\ idemStore' = IF EnableIdempotentLog
                            THEN idemStore \cup {"reserve_key"}
                            ELSE idemStore
    /\ pendingAck' = "ReserveAck"
    /\ UNCHANGED <<sagaStatus, orchStep, durableLog, chargeCount, refundCount, crashes>>

\* Step 2b (failure): Out-of-stock rejects reservation (cannot fail if already reserved).
ExecReserveFail ==
    /\ orchStep = "ReserveSent"
    /\ pendingAck = "none"
    /\ "reserve_key" \notin idemStore
    /\ invReserved = 0
    /\ pendingAck' = "ReserveFailAck"
    /\ UNCHANGED <<sagaStatus, orchStep, durableLog, idemStore,
                   chargeCount, refundCount, invReserved, crashes>>

\* Step 2c (success ack): Orchestrator records ReserveLogged in WAL.
AckReserveSuccess ==
    /\ orchStep = "ReserveSent"
    /\ pendingAck = "ReserveAck"
    /\ pendingAck' = "none"
    /\ orchStep' = "ReserveDone"
    /\ durableLog' = IF EnableIdempotentLog
                     THEN durableLog \cup {"ReserveLogged"}
                     ELSE durableLog
    /\ UNCHANGED <<sagaStatus, idemStore, chargeCount, refundCount, invReserved, crashes>>

\* Step 2c (failure ack): Orchestrator enters reverse compensation.
AckReserveFail ==
    /\ orchStep = "ReserveSent"
    /\ pendingAck = "ReserveFailAck"
    /\ pendingAck' = "none"
    /\ sagaStatus' = "Compensating"
    /\ orchStep' = "ChargeDone"
    /\ durableLog' = IF EnableIdempotentLog
                     THEN durableLog \cup {"ReserveFailed"}
                     ELSE durableLog
    /\ UNCHANGED <<idemStore, chargeCount, refundCount, invReserved, crashes>>

\* Compensation Step 1a: Orchestrator dispatches RefundPayment RPC.
SendCompensate ==
    /\ sagaStatus = "Compensating"
    /\ orchStep = "ChargeDone"
    /\ pendingAck = "none"
    /\ orchStep' = "CompSent"
    /\ UNCHANGED <<sagaStatus, pendingAck, durableLog, idemStore,
                   chargeCount, refundCount, invReserved, crashes>>

\* Compensation Step 1b: Payment service executes refund (deduped if guard enabled).
ExecCompensate ==
    /\ orchStep = "CompSent"
    /\ pendingAck = "none"
    /\ refundCount < MaxOps
    /\ IF EnableIdempotentLog /\ "refund_key" \in idemStore
       THEN UNCHANGED <<refundCount, idemStore>>
       ELSE /\ refundCount' = refundCount + 1
            /\ idemStore' = IF EnableIdempotentLog
                            THEN idemStore \cup {"refund_key"}
                            ELSE idemStore
    /\ pendingAck' = "RefundAck"
    /\ UNCHANGED <<sagaStatus, orchStep, durableLog, chargeCount, invReserved, crashes>>

\* Compensation Step 1c: Orchestrator receives RefundAck and commits to WAL.
AckCompensate ==
    /\ orchStep = "CompSent"
    /\ pendingAck = "RefundAck"
    /\ pendingAck' = "none"
    /\ orchStep' = "CompDone"
    /\ durableLog' = IF EnableIdempotentLog
                     THEN durableLog \cup {"RefundLogged"}
                     ELSE durableLog
    /\ UNCHANGED <<sagaStatus, idemStore, chargeCount, refundCount, invReserved, crashes>>

\* Commit saga once both forward steps succeeded.
FinishCommit ==
    /\ sagaStatus = "Running"
    /\ orchStep = "ReserveDone"
    /\ pendingAck = "none"
    /\ sagaStatus' = "Committed"
    /\ orchStep' = "Finished"
    /\ UNCHANGED <<pendingAck, durableLog, idemStore,
                   chargeCount, refundCount, invReserved, crashes>>

\* Abort saga once reverse compensation completed.
FinishAbort ==
    /\ sagaStatus = "Compensating"
    /\ orchStep = "CompDone"
    /\ pendingAck = "none"
    /\ sagaStatus' = "Aborted"
    /\ orchStep' = "Finished"
    /\ UNCHANGED <<pendingAck, durableLog, idemStore,
                   chargeCount, refundCount, invReserved, crashes>>

\* Orchestrator crashes mid-flight, losing volatile memory and any in-flight reply.
OrchestratorCrash ==
    /\ crashes < MaxCrashes
    /\ sagaStatus \in {"Running", "Compensating"}
    /\ orchStep \notin {"Init", "Crashed", "Finished"}
    /\ crashes' = crashes + 1
    /\ orchStep' = "Crashed"
    /\ pendingAck' = "none"
    /\ UNCHANGED <<sagaStatus, durableLog, idemStore,
                   chargeCount, refundCount, invReserved>>

\* Orchestrator restarts: replays durableLog if enabled, else restarts blind from Init.
OrchestratorRecover ==
    /\ orchStep = "Crashed"
    /\ IF ~EnableIdempotentLog
       THEN /\ orchStep' = "Init"
            /\ sagaStatus' = "Running"
       ELSE IF "RefundLogged" \in durableLog
            THEN /\ orchStep' = "CompDone"
                 /\ sagaStatus' = "Compensating"
            ELSE IF "ReserveFailed" \in durableLog
                 THEN /\ orchStep' = "ChargeDone"
                      /\ sagaStatus' = "Compensating"
                 ELSE IF "ReserveLogged" \in durableLog
                      THEN /\ orchStep' = "ReserveDone"
                           /\ sagaStatus' = "Running"
                      ELSE IF "ChargeLogged" \in durableLog
                           THEN /\ orchStep' = "ChargeDone"
                                /\ sagaStatus' = "Running"
                           ELSE /\ orchStep' = "Init"
                                /\ sagaStatus' = "Running"
    /\ UNCHANGED <<pendingAck, durableLog, idemStore,
                   chargeCount, refundCount, invReserved, crashes>>

Next ==
    \/ SendCharge
    \/ ExecCharge
    \/ AckCharge
    \/ SendReserve
    \/ ExecReserveSuccess
    \/ ExecReserveFail
    \/ AckReserveSuccess
    \/ AckReserveFail
    \/ SendCompensate
    \/ ExecCompensate
    \/ AckCompensate
    \/ FinishCommit
    \/ FinishAbort
    \/ OrchestratorCrash
    \/ OrchestratorRecover

Spec == Init /\ [][Next]_vars

\* Safety invariant: no duplicate charge/reservation, and terminal outcomes balance.
ConsistentOutcome ==
    /\ chargeCount <= 1
    /\ refundCount <= chargeCount
    /\ invReserved <= 1
    /\ (sagaStatus = "Committed" => (chargeCount - refundCount = 1 /\ invReserved = 1))
    /\ (sagaStatus = "Aborted" => (chargeCount - refundCount = 0 /\ invReserved = 0))

=============================================================================
