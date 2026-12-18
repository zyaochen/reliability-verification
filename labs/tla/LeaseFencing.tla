---------------------------- MODULE LeaseFencing ----------------------------
\* Formal specification of Leases, GC Pauses, and Monotonic Fencing Tokens (VER-02).
\*
\* Models clients acquiring time-bounded leases from a lock service and writing
\* to a shared storage node. A client may suffer a JVM GC pause after preparing
\* a write; while paused, its lease expires and a newer client commits a write
\* with a higher fencing token. Toggle EnableFencing to contrast:
\*   - FALSE (Buggy): Storage applies arriving writes blindly, letting a resumed
\*                    zombie client overwrite newer data with a stale token.
\*   - TRUE  (Fixed): Storage tracks monotonic maxToken and rejects any write
\*                    carrying token < maxToken.

EXTENDS Naturals

CONSTANTS
    MaxToken,           \* Maximum monotonic fencing token issued by lock service
    EnableFencing       \* Guard: storage rejects writes with token < maxToken

Clients == {"c1", "c2"}

VARIABLES
    lockToken,          \* 0..MaxToken (monotonic token counter on lock service)
    leaseHolder,        \* Clients \cup {"none"}
    clientToken,        \* [Clients -> 0..MaxToken] (token held by each client)
    pendingWrite,       \* [Clients -> 0..MaxToken] (in-flight write token; 0 = none)
    paused,             \* [Clients -> BOOLEAN] (client stalled in GC pause)
    storageVal,         \* 0..MaxToken (token of the most recent write applied)
    maxToken            \* 0..MaxToken (highest token ever applied to storage)

vars == <<
    lockToken, leaseHolder, clientToken, pendingWrite,
    paused, storageVal, maxToken
>>

TypeOK ==
    /\ lockToken \in 0..MaxToken
    /\ leaseHolder \in Clients \cup {"none"}
    /\ clientToken \in [Clients -> 0..MaxToken]
    /\ pendingWrite \in [Clients -> 0..MaxToken]
    /\ paused \in [Clients -> BOOLEAN]
    /\ storageVal \in 0..MaxToken
    /\ maxToken \in 0..MaxToken

Init ==
    /\ lockToken = 0
    /\ leaseHolder = "none"
    /\ clientToken = [c \in Clients |-> 0]
    /\ pendingWrite = [c \in Clients |-> 0]
    /\ paused = [c \in Clients |-> FALSE]
    /\ storageVal = 0
    /\ maxToken = 0

\* An idle, unpaused client acquires an exclusive lease and receives a fresh token.
AcquireLease(c) ==
    /\ leaseHolder = "none"
    /\ ~paused[c]
    /\ pendingWrite[c] = 0
    /\ lockToken < MaxToken
    /\ lockToken' = lockToken + 1
    /\ leaseHolder' = c
    /\ clientToken' = [clientToken EXCEPT ![c] = lockToken + 1]
    /\ UNCHANGED <<pendingWrite, paused, storageVal, maxToken>>

\* Current lease holder prepares a write carrying its fencing token.
PrepareWrite(c) ==
    /\ leaseHolder = c
    /\ ~paused[c]
    /\ clientToken[c] > 0
    /\ pendingWrite[c] = 0
    /\ pendingWrite' = [pendingWrite EXCEPT ![c] = clientToken[c]]
    /\ UNCHANGED <<lockToken, leaseHolder, clientToken, paused, storageVal, maxToken>>

\* Client enters a stop-the-world GC pause longer than lease TTL; lock service revokes lease.
GCPauseExceedsLease(c) ==
    /\ leaseHolder = c
    /\ ~paused[c]
    /\ pendingWrite[c] > 0
    /\ paused' = [paused EXCEPT ![c] = TRUE]
    /\ leaseHolder' = "none"
    /\ UNCHANGED <<lockToken, clientToken, pendingWrite, storageVal, maxToken>>

\* Paused client wakes up from GC (still unaware its lease expired).
GCResume(c) ==
    /\ paused[c]
    /\ paused' = [paused EXCEPT ![c] = FALSE]
    /\ UNCHANGED <<lockToken, leaseHolder, clientToken, pendingWrite, storageVal, maxToken>>

\* Client voluntarily releases its lease after finishing work.
ReleaseLease(c) ==
    /\ leaseHolder = c
    /\ ~paused[c]
    /\ pendingWrite[c] = 0
    /\ leaseHolder' = "none"
    /\ UNCHANGED <<lockToken, clientToken, pendingWrite, paused, storageVal, maxToken>>

\* Storage receives and processes a pending write from an unpaused client.
\* Guard (EnableFencing): reject writes whose token is strictly less than maxToken.
StorageProcessWrite(c) ==
    /\ ~paused[c]
    /\ pendingWrite[c] > 0
    /\ LET tok == pendingWrite[c]
       IN  IF EnableFencing /\ tok < maxToken
           THEN \* Fencing token rejected by storage node
                /\ pendingWrite' = [pendingWrite EXCEPT ![c] = 0]
                /\ UNCHANGED <<storageVal, maxToken>>
           ELSE \* Write applied to storage node
                /\ storageVal' = tok
                /\ maxToken' = IF tok > maxToken THEN tok ELSE maxToken
                /\ pendingWrite' = [pendingWrite EXCEPT ![c] = 0]
    /\ UNCHANGED <<lockToken, leaseHolder, clientToken, paused>>

Next ==
    \E c \in Clients :
        \/ AcquireLease(c)
        \/ PrepareWrite(c)
        \/ GCPauseExceedsLease(c)
        \/ GCResume(c)
        \/ ReleaseLease(c)
        \/ StorageProcessWrite(c)

Spec == Init /\ [][Next]_vars

\* Safety invariant: storage never regresses to a value from an older fencing token.
NoStaleWrite ==
    storageVal >= maxToken

=============================================================================
