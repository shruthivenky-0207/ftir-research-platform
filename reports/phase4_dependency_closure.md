# Phase 4 Dependency Closure Register

Updated 2026-11-10 (new execution window). This replaces the earlier hard-stop handoff. **Creating a document doesn't mean its approval has been received.**

| # | Dependency | Owner | Status | Evidence | Blocking dependency | Next action | Downstream effect |
|---|---|---|---|---|---|---|---|
| 1 | Q1 Water/matrix + baseline method | PI + lab | PENDING LAB | `phase4_lab_decision_package.md` Q1; 89% of high-AB peaks at 3100–3700 cm⁻¹ | none | Send `phase4_lab_questions_email.md` | Selects the Gold `config_id`; matching mask |
| 2 | Q2 Filter material; mask 1199–1250 cm⁻¹ | Lab | PENDING LAB | median min AB 0.63; edge step | none | email | Phase 5 `mask_ranges` |
| 3 | Q3 High-AB threshold | Instrument specialist | PENDING LAB | 6.57% / 29.1% / 0.25% at 2.5 / 2.0 / 3.0 | none | email | Gold WARNING / EXCLUDED counts |
| 4 | Q4 Dead-pixel fill (AB = 6.0) | Instrument specialist | PENDING LAB | 201 spectra = Silver NONFINITE set | none | email | Formalizes an existing INVALID rule |
| 5 | Q5 Background pixels | PI + lab | PENDING LAB | near-empty pixels amplified by L2 | masks or a threshold | email | Phase 5 eligibility |
| 6 | Q6 Water-vapour reference | Lab | PENDING LAB | two ratio rules failed (53%, 95%) | reference spectrum | email | Optional vapour correction |
| 7 | Q7 Polymer reference library | PI | PENDING LAB | no references in the project | library files plus license | email | **Blocks all real identification** |
| 8 | Gold table creation (Approval A) | User | PENDING USER | User said "do the rest"; Claude's attempt was **blocked by the permission policy**; script ready and policy validated | user runs the script | `! config/databricks_gold_integration/create_gold.sh` | UC Gold tables |
| 9 | Full Gold run (Approval B) | User + lab | BLOCKED | §B; estimate ~$2–5, cap $10 | #1–5, #8 | Lab answers, then run with the cap | Production Gold |
| 10 | Databricks billing verification | User | **COMPLETE** | `system.billing.usage` + `list_prices` queried 2026-11-10: Premium tier, $26.02 list for 11-08 to 11-10 (networking $13.20, SQL $9.98, jobs $1.10, predictive optimization $1.62) | — | Re-check after any run | Cost cap for B set ($10) |
| 11 | Sample 261005 recovery | Lab | BLOCKED | 0 `.0`; cubes keep only reference/0; new: 3,057 standalone NPZ with negative channels (1 tile inspected) | lab originals or explanation | Send `sample_261005_recovery_request.md` | Adds the third sample |
| 12 | AWS access key …WARL deactivation | User | PENDING USER | Still **Active** (verified 2026-11-10); last used 2026-10-26; `aws login` works. Claude's earlier attempt was blocked by the permission policy. | user action | Run the command in `phase3_security_followups.md` | Removes a long-lived credential |

**Emails:** both drafts are addressed From/To shruthi._.venky@tamu.edu for forwarding. Not sent: the Gmail connector isn't authorized in this session.

**This window:** no emails were sent and no approvals were assumed. No cloud resources were created or modified (the Gold credential attempt was blocked before anything was created). Compute used: the Serverless Starter Warehouse ran read-only `system.billing` queries at the user's instruction (about 0.8 DBU, ~$0.57 list on 2026-11-10; auto-stops after 10 min). Read-only S3: one listing plus one 16 MB NPZ download.
