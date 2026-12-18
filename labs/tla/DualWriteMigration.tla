------------------------- MODULE DualWriteMigration -------------------------
\* Formal specification of Online Dual-Write Migration & Historical Backfill (VER-04).
\*
\* Models migrating keys from OldDB to NewDB while live traffic dual-writes to
\* both databases and an asynchronous backfill worker copies historical rows.
\* Toggle EnableVersionCAS to contrast:
\*   - FALSE (Buggy): Backfill overwrites NewDB unconditionally, silently
\*                    regressing a row that live dual-write already updated.
\*   - TRUE  (Fixed): Backfill and dual-write apply version-guarded CAS
\*                    (UPDATE ... WHERE version < incoming_version).

EXTENDS Naturals

CONSTANTS
    MaxVer,             \* Maximum logical row version modeled
    EnableVersionCAS    \* Guard: require incoming version > current NewDB version

Keys == {"k1", "k2"}

VARIABLES
    oldVer,             \* [Keys -> 1..MaxVer] (authoritative version in OldDB)
    newVer,             \* [Keys -> 0..MaxVer] (current version in NewDB; 0 = absent)
    maxNewVer,          \* [Keys -> 0..MaxVer] (highest version ever written to NewDB)
    pendingDual,        \* [Keys -> 0..MaxVer] (in-flight live dual-write version)
    backfillBuf,        \* [Keys -> 0..MaxVer] (snapshot read by backfill worker)
    readTarget          \* {"OldDB", "NewDB"} (where application reads are routed)

vars == <<oldVer, newVer, maxNewVer, pendingDual, backfillBuf, readTarget>>

Max(a, b) == IF a >= b THEN a ELSE b

TypeOK ==
    /\ oldVer \in [Keys -> 1..MaxVer]
    /\ newVer \in [Keys -> 0..MaxVer]
    /\ maxNewVer \in [Keys -> 0..MaxVer]
    /\ pendingDual \in [Keys -> 0..MaxVer]
    /\ backfillBuf \in [Keys -> 0..MaxVer]
    /\ readTarget \in {"OldDB", "NewDB"}

Init ==
    /\ oldVer = [k \in Keys |-> 1]
    /\ newVer = [k \in Keys |-> 0]
    /\ maxNewVer = [k \in Keys |-> 0]
    /\ pendingDual = [k \in Keys |-> 0]
    /\ backfillBuf = [k \in Keys |-> 0]
    /\ readTarget = "OldDB"

\* Background backfill worker reads historical row snapshot from OldDB.
BackfillRead(k) ==
    /\ readTarget = "OldDB"
    /\ backfillBuf[k] = 0
    /\ backfillBuf' = [backfillBuf EXCEPT ![k] = oldVer[k]]
    /\ UNCHANGED <<oldVer, newVer, maxNewVer, pendingDual, readTarget>>

\* Live traffic writes a new version to OldDB and enqueues dual-write to NewDB.
LiveWriteOld(k) ==
    /\ oldVer[k] < MaxVer
    /\ pendingDual[k] = 0
    /\ LET nextV == oldVer[k] + 1
       IN  /\ oldVer' = [oldVer EXCEPT ![k] = nextV]
           /\ pendingDual' = [pendingDual EXCEPT ![k] = nextV]
    /\ UNCHANGED <<newVer, maxNewVer, backfillBuf, readTarget>>

\* In-flight live dual-write lands on NewDB.
LiveDualWriteNew(k) ==
    /\ pendingDual[k] > 0
    /\ LET v == pendingDual[k]
           applied == IF EnableVersionCAS THEN Max(newVer[k], v) ELSE v
       IN  /\ newVer' = [newVer EXCEPT ![k] = applied]
           /\ maxNewVer' = [maxNewVer EXCEPT ![k] = Max(maxNewVer[k], applied)]
           /\ pendingDual' = [pendingDual EXCEPT ![k] = 0]
    /\ UNCHANGED <<oldVer, backfillBuf, readTarget>>

\* Backfill worker flushes its buffered snapshot to NewDB.
\* Guard (EnableVersionCAS): conditional upsert preserves newer live writes.
BackfillWriteNew(k) ==
    /\ backfillBuf[k] > 0
    /\ LET v == backfillBuf[k]
           applied == IF EnableVersionCAS THEN Max(newVer[k], v) ELSE v
       IN  /\ newVer' = [newVer EXCEPT ![k] = applied]
           /\ maxNewVer' = [maxNewVer EXCEPT ![k] = Max(maxNewVer[k], applied)]
           /\ backfillBuf' = [backfillBuf EXCEPT ![k] = 0]
    /\ UNCHANGED <<oldVer, pendingDual, readTarget>>

\* Cut over application reads to NewDB once all keys are caught up and idle.
CutoverRead ==
    /\ readTarget = "OldDB"
    /\ \A k \in Keys :
        /\ backfillBuf[k] = 0
        /\ pendingDual[k] = 0
        /\ newVer[k] = oldVer[k]
    /\ readTarget' = "NewDB"
    /\ UNCHANGED <<oldVer, newVer, maxNewVer, pendingDual, backfillBuf>>

Next ==
    \/ CutoverRead
    \/ \E k \in Keys :
        \/ BackfillRead(k)
        \/ LiveWriteOld(k)
        \/ LiveDualWriteNew(k)
        \/ BackfillWriteNew(k)

Spec == Init /\ [][Next]_vars

\* Safety invariant: NewDB never silently regresses to a version older than its peak.
NoDataRegression ==
    \A k \in Keys : newVer[k] >= maxNewVer[k]

=============================================================================
