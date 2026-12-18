-------------------------- MODULE CertRotationLock --------------------------
\* Formal specification of Short-Lived CA Rotation & Webhook Lockout (VER-07).
\*
\* Models cluster CA trust-bundle rotation when an admission webhook validates
\* API mutations using the same cluster CA. Toggle EnableDualRootEscape:
\*   - FALSE (Buggy): Single-root swap overwrites trustBundle with {nextCA}
\*                    before webhook and workloads are re-signed, breaking TLS
\*                    authentication and locking out self-healing mutations.
\*   - TRUE  (Fixed): Dual-root overlap window keeps {oldCA, nextCA} trusted
\*                    until webhook and all workloads rotate to nextCA, and
\*                    critical system namespaces hold a webhook escape hatch.

EXTENDS Naturals, FiniteSets

CONSTANTS
    MaxCA,                  \* Maximum CA generation modeled
    EnableDualRootEscape    \* Guard: dual-root trust window + system escape hatch

Workloads == {"cert_mgr", "ingress", "api_client", "worker"}

VARIABLES
    activeCA,               \* 1..MaxCA (current target CA generation)
    nextCA,                 \* 1..MaxCA (incoming CA generation during rotation)
    caIssued,               \* SUBSET (1..MaxCA)
    trustBundle,            \* SUBSET (1..MaxCA) (active API server trust roots)
    stagedBundle,           \* SUBSET (1..MaxCA) (staged ConfigMap bundle)
    webhookCA,              \* 1..MaxCA (CA signing the admission webhook cert)
    webhookUp,              \* BOOLEAN (webhook pod liveness)
    systemExempt,           \* BOOLEAN (critical system namespaces bypass webhook)
    workloadCA,             \* [Workloads -> 1..MaxCA]
    phase                   \* {"Steady", "GenCA", "StageTrust", "RotateCerts", "Prune"}

vars == <<
    activeCA, nextCA, caIssued, trustBundle, stagedBundle,
    webhookCA, webhookUp, systemExempt, workloadCA, phase
>>

TypeOK ==
    /\ activeCA \in 1..MaxCA
    /\ nextCA \in 1..MaxCA
    /\ caIssued \subseteq (1..MaxCA)
    /\ trustBundle \subseteq (1..MaxCA)
    /\ stagedBundle \subseteq (1..MaxCA)
    /\ webhookCA \in 1..MaxCA
    /\ webhookUp \in BOOLEAN
    /\ systemExempt \in BOOLEAN
    /\ workloadCA \in [Workloads -> 1..MaxCA]
    /\ phase \in {"Steady", "GenCA", "StageTrust", "RotateCerts", "Prune"}

Init ==
    /\ activeCA = 1
    /\ nextCA = 1
    /\ caIssued = {1}
    /\ trustBundle = {1}
    /\ stagedBundle = {1}
    /\ webhookCA = 1
    /\ webhookUp = TRUE
    /\ systemExempt = EnableDualRootEscape
    /\ workloadCA = [w \in Workloads |-> 1]
    /\ phase = "Steady"

\* Operator starts a scheduled CA rotation to the next generation.
StartRotation ==
    /\ phase = "Steady"
    /\ activeCA < MaxCA
    /\ nextCA' = activeCA + 1
    /\ phase' = "GenCA"
    /\ UNCHANGED <<activeCA, caIssued, trustBundle, stagedBundle,
                   webhookCA, webhookUp, systemExempt, workloadCA>>

\* PKI generates the new root CA keypair.
GenerateNewCA ==
    /\ phase = "GenCA"
    /\ caIssued' = caIssued \cup {nextCA}
    /\ phase' = "StageTrust"
    /\ UNCHANGED <<activeCA, nextCA, trustBundle, stagedBundle,
                   webhookCA, webhookUp, systemExempt, workloadCA>>

\* Stage the updated trust bundle ConfigMap.
\* Guard (EnableDualRootEscape): union old and new roots instead of replacing.
StageTrustBundle ==
    /\ phase = "StageTrust"
    /\ stagedBundle' = IF EnableDualRootEscape
                       THEN trustBundle \cup {nextCA}
                       ELSE {nextCA}
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle,
                   webhookCA, webhookUp, systemExempt, workloadCA, phase>>

\* API server reloads the staged trust bundle into live TLS verification.
ActivateTrustBundle ==
    /\ phase = "StageTrust"
    /\ stagedBundle # trustBundle
    /\ trustBundle' = stagedBundle
    /\ phase' = "RotateCerts"
    /\ UNCHANGED <<activeCA, nextCA, caIssued, stagedBundle,
                   webhookCA, webhookUp, systemExempt, workloadCA>>

\* Re-sign the admission webhook serving certificate with nextCA.
RotateWebhookCert ==
    /\ phase = "RotateCerts"
    /\ webhookCA # nextCA
    /\ nextCA \in trustBundle
    /\ webhookCA' = nextCA
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle, stagedBundle,
                   webhookUp, systemExempt, workloadCA, phase>>

\* Re-sign a workload / cert-manager client certificate with nextCA.
RotateWorkloadCert(w) ==
    /\ phase = "RotateCerts"
    /\ workloadCA[w] # nextCA
    /\ nextCA \in trustBundle
    /\ workloadCA' = [workloadCA EXCEPT ![w] = nextCA]
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle, stagedBundle,
                   webhookCA, webhookUp, systemExempt, phase>>

\* Enter prune phase once webhook and every workload hold nextCA certificates.
ReadyToPrune ==
    /\ phase = "RotateCerts"
    /\ webhookCA = nextCA
    /\ \A w \in Workloads : workloadCA[w] = nextCA
    /\ phase' = "Prune"
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle, stagedBundle,
                   webhookCA, webhookUp, systemExempt, workloadCA>>

\* Remove expired old CA root from trustBundle and finalize rotation.
PruneOldRoot ==
    /\ phase = "Prune"
    /\ trustBundle' = {nextCA}
    /\ stagedBundle' = {nextCA}
    /\ activeCA' = nextCA
    /\ phase' = "Steady"
    /\ UNCHANGED <<nextCA, caIssued, webhookCA, webhookUp, systemExempt, workloadCA>>

\* Transient webhook pod restart during certificate reload.
WebhookReloadStart ==
    /\ phase = "RotateCerts"
    /\ webhookUp
    /\ webhookUp' = FALSE
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle, stagedBundle,
                   webhookCA, systemExempt, workloadCA, phase>>

WebhookReloadDone ==
    /\ ~webhookUp
    /\ webhookUp' = TRUE
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle, stagedBundle,
                   webhookCA, systemExempt, workloadCA, phase>>

Next ==
    \/ StartRotation
    \/ GenerateNewCA
    \/ StageTrustBundle
    \/ ActivateTrustBundle
    \/ RotateWebhookCert
    \/ ReadyToPrune
    \/ PruneOldRoot
    \/ WebhookReloadStart
    \/ WebhookReloadDone
    \/ \E w \in Workloads : RotateWorkloadCert(w)

Spec == Init /\ [][Next]_vars

\* All workloads can authenticate against the active trust bundle.
ClientsCanAuth ==
    \A w \in Workloads : workloadCA[w] \in trustBundle

\* Admission webhook is reachable with valid TLS, or critical namespaces bypass it.
CanSelfHeal ==
    (webhookUp /\ webhookCA \in trustBundle) \/ systemExempt

\* Safety invariant: cluster never locks out authentication or control-plane recovery.
NoClusterLockout ==
    ClientsCanAuth /\ CanSelfHeal

=============================================================================
