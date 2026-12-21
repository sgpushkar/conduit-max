# Pushkar · Agent orchestration and integration

Read the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy) first. Record what you will reuse before proposing new files. Pushkar coordinates integration after independent testing and review.

Own the typed LangGraph workflow, integration adapters, shared contracts and end-to-end release gates. Carry the unassigned backend safety, verification, identity and delivery work through coordinated integration. Other owners implement and test their own modules.

**P01–P12 have local test evidence. Production rollout is blocked.** The [cutover rehearsal](recovery.md) reproduced A16 during memory shutdown. See the [test log](IMPLEMENTATION_LOG.md) and [integration guide](INTEGRATION_GUIDE.md). P05–P11 use simulated effects, disposable storage and synthetic teammate inputs. Y07, S08, S09, U06 and U08 compatibility and integrated service checks remain pending. [0002](0002_PROPOSAL.md) and [0003](0003_PROPOSAL.md) remain proposals.

## First handoff

Take Yash’s coverage and rescan adapter, Soham’s broker and analysis ports, and Sukant’s event/report projections. Exercise each with synthetic envelopes before importing production services. Keep an adapter per module and a single state-transition authority.

## Working documents

- [Task sequence](TASK_BREAKDOWN.md) tracks P01 through P12.
- [Ownership](FILE_OWNERSHIP.md) defines the edit boundary. Pushkar selected the existing feature branch for this work.
- [Integration guide](INTEGRATION_GUIDE.md) contains the common contract, independent setup and production handoff.
- [Test gates](TESTING_AND_ACCEPTANCE.md) define proof for acceptance.
- [Implementation log](IMPLEMENTATION_LOG.md) records decisions, blockers and test evidence.

Use the [team overview](../TEAM_IMPLEMENTATION_OVERVIEW.md) to coordinate dependencies. Roadmap numbers refer to future production integration. Local work may use contract fixtures while upstream modules are pending.
