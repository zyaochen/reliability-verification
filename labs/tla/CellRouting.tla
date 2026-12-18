---------------------------- MODULE CellRouting ----------------------------
\* Formal specification of Multi-Cell Tenant Failover & Route Epoch Fence (VER-14).
\*
\* Models edge routers asynchronously pulling tenant->cell routing tables while
\* a control plane migrates a tenant from one cell to another.
\* Toggle EnableEpochDrain to contrast:
\*   - FALSE (Buggy): Target cell begins accepting writes before old cell is
\*                    fenced and drained; stale routers hit old cell while fresh
\*                    routers hit new cell, causing dual-cell writes for a tenant.
\*   - TRUE  (Fixed): Control plane bumps routing epoch, fences old cell against
\*                    stale epochs, waits for in-flight writes to drain, and only
\*                    then opens target cell for writes.

EXTENDS Naturals, FiniteSets

CONSTANTS
    MaxEpoch,           \* Maximum routing epoch modeled
    EnableEpochDrain    \* Guard: fence old cell + drain in-flight writes first

Cells == {"cell1", "cell2"}
Routers == {"r1", "r2", "r3"}
Tenants == {"t1"}

VARIABLES
    ctrlCell,           \* [Tenants -> Cells] (authoritative target cell)
    ctrlEpoch,          \* [Tenants -> 1..MaxEpoch]
    migPhase,           \* [Tenants -> {"Steady", "Fencing", "Draining"}]
    routerCell,         \* [Routers -> [Tenants -> Cells]]
    routerEpoch,        \* [Routers -> [Tenants -> 1..MaxEpoch]]
    cellAccepting,      \* [Cells -> [Tenants -> BOOLEAN]]
    cellEpoch,          \* [Cells -> [Tenants -> 1..MaxEpoch]]
    activeWrite         \* [Cells -> [Tenants -> BOOLEAN]]

vars == <<
    ctrlCell, ctrlEpoch, migPhase, routerCell, routerEpoch,
    cellAccepting, cellEpoch, activeWrite
>>

TypeOK ==
    /\ ctrlCell \in [Tenants -> Cells]
    /\ ctrlEpoch \in [Tenants -> 1..MaxEpoch]
    /\ migPhase \in [Tenants -> {"Steady", "Fencing", "Draining"}]
    /\ routerCell \in [Routers -> [Tenants -> Cells]]
    /\ routerEpoch \in [Routers -> [Tenants -> 1..MaxEpoch]]
    /\ cellAccepting \in [Cells -> [Tenants -> BOOLEAN]]
    /\ cellEpoch \in [Cells -> [Tenants -> 1..MaxEpoch]]
    /\ activeWrite \in [Cells -> [Tenants -> BOOLEAN]]

Init ==
    /\ ctrlCell = [t \in Tenants |-> "cell1"]
    /\ ctrlEpoch = [t \in Tenants |-> 1]
    /\ migPhase = [t \in Tenants |-> "Steady"]
    /\ routerCell = [r \in Routers |-> [t \in Tenants |-> "cell1"]]
    /\ routerEpoch = [r \in Routers |-> [t \in Tenants |-> 1]]
    /\ cellAccepting = [c \in Cells |-> [t \in Tenants |-> c = "cell1"]]
    /\ cellEpoch = [c \in Cells |-> [t \in Tenants |-> 1]]
    /\ activeWrite = [c \in Cells |-> [t \in Tenants |-> FALSE]]

\* Control plane starts migrating tenant t to destination cell dst.
StartMigration(t, dst) ==
    /\ migPhase[t] = "Steady"
    /\ dst # ctrlCell[t]
    /\ ctrlEpoch[t] < MaxEpoch
    /\ LET nextE == ctrlEpoch[t] + 1
       IN  /\ ctrlCell' = [ctrlCell EXCEPT ![t] = dst]
           /\ ctrlEpoch' = [ctrlEpoch EXCEPT ![t] = nextE]
           /\ IF EnableEpochDrain
              THEN /\ migPhase' = [migPhase EXCEPT ![t] = "Fencing"]
                   /\ UNCHANGED <<cellAccepting, cellEpoch>>
              ELSE \* Buggy shortcut: immediately open destination cell without drain
                   /\ migPhase' = [migPhase EXCEPT ![t] = "Steady"]
                   /\ cellAccepting' = [cellAccepting EXCEPT ![dst][t] = TRUE]
                   /\ cellEpoch' = [cellEpoch EXCEPT ![dst][t] = nextE]
    /\ UNCHANGED <<routerCell, routerEpoch, activeWrite>>

\* Old cell raises epoch fence and stops accepting new writes for tenant t.
FenceOldCell(t) ==
    /\ EnableEpochDrain
    /\ migPhase[t] = "Fencing"
    /\ LET old == CHOOSE c \in Cells : c # ctrlCell[t]
       IN  /\ cellAccepting' = [cellAccepting EXCEPT ![old][t] = FALSE]
           /\ cellEpoch' = [cellEpoch EXCEPT ![old][t] = ctrlEpoch[t]]
           /\ migPhase' = [migPhase EXCEPT ![t] = "Draining"]
    /\ UNCHANGED <<ctrlCell, ctrlEpoch, routerCell, routerEpoch, activeWrite>>

\* Once old cell has drained in-flight writes, open target cell at the new epoch.
CompleteDrainAndOpen(t) ==
    /\ EnableEpochDrain
    /\ migPhase[t] = "Draining"
    /\ LET old == CHOOSE c \in Cells : c # ctrlCell[t]
           dst == ctrlCell[t]
       IN  /\ ~activeWrite[old][t]
           /\ cellAccepting' = [cellAccepting EXCEPT ![dst][t] = TRUE]
           /\ cellEpoch' = [cellEpoch EXCEPT ![dst][t] = ctrlEpoch[t]]
           /\ migPhase' = [migPhase EXCEPT ![t] = "Steady"]
    /\ UNCHANGED <<ctrlCell, ctrlEpoch, routerCell, routerEpoch, activeWrite>>

\* Edge router asynchronously pulls the latest routing table from control plane.
SyncRouter(r, t) ==
    /\ routerEpoch[r][t] < ctrlEpoch[t]
    /\ routerCell' = [routerCell EXCEPT ![r][t] = ctrlCell[t]]
    /\ routerEpoch' = [routerEpoch EXCEPT ![r][t] = ctrlEpoch[t]]
    /\ UNCHANGED <<ctrlCell, ctrlEpoch, migPhase, cellAccepting, cellEpoch, activeWrite>>

\* Edge router dispatches a write for tenant t to its locally cached cell.
BeginWrite(r, t) ==
    /\ LET c == routerCell[r][t]
           e == routerEpoch[r][t]
       IN  /\ ~activeWrite[c][t]
           /\ cellAccepting[c][t]
           /\ (EnableEpochDrain => e >= cellEpoch[c][t])
           /\ activeWrite' = [activeWrite EXCEPT ![c][t] = TRUE]
    /\ UNCHANGED <<ctrlCell, ctrlEpoch, migPhase, routerCell, routerEpoch, cellAccepting, cellEpoch>>

\* An in-flight write on cell c finishes and releases the slot.
FinishWrite(c, t) ==
    /\ activeWrite[c][t]
    /\ activeWrite' = [activeWrite EXCEPT ![c][t] = FALSE]
    /\ UNCHANGED <<ctrlCell, ctrlEpoch, migPhase, routerCell, routerEpoch, cellAccepting, cellEpoch>>

Next ==
    \/ \E t \in Tenants, dst \in Cells : StartMigration(t, dst)
    \/ \E t \in Tenants : FenceOldCell(t) \/ CompleteDrainAndOpen(t)
    \/ \E r \in Routers, t \in Tenants : SyncRouter(r, t) \/ BeginWrite(r, t)
    \/ \E c \in Cells, t \in Tenants : FinishWrite(c, t)

Spec == Init /\ [][Next]_vars

\* Safety invariant: no tenant ever has concurrent active writes in two cells.
ExclusiveTenantRouting ==
    \A t \in Tenants :
        Cardinality({c \in Cells : activeWrite[c][t]}) <= 1

=============================================================================
