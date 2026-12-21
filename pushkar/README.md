# Pushkar · Agent orchestration and integration

Read the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy) first. Record what you will reuse before proposing new files. Pushkar coordinates integration after independent testing and review.

Own the typed LangGraph workflow, integration adapters, shared contracts and end-to-end release gates. Carry the unassigned backend safety, verification, identity and delivery work through coordinated integration. Other owners implement and test their own modules.

**Current state** — P01–P11 are locally tested on `feat/pushkar-agent-orchestration-integration`. See the [run instructions](INTEGRATION_GUIDE.md) and [test log](IMPLEMENTATION_LOG.md). P05 models manual approval with simulated provider effects. P06 tests durable coordination with SQLite and a fake broker. P07 uses an injected LangGraph pipeline. P08 recovery is tested with memory checkpoints. P11 uses synthetic host advice and report inputs. P10 uses a simulated S08 broker. P09 uses synthetic Y07 inputs. [0002](0002_PROPOSAL.md) and [0003](0003_PROPOSAL.md) are proposals for review. Live integration, Y03 compatibility and team review remain pending.

## First handoff

Take Yash’s coverage and rescan adapter, Soham’s broker and analysis ports, and Sukant’s event/report projections. Exercise each with synthetic envelopes before importing production services. Keep an adapter per module and a single state-transition authority.

## Working documents

- [Task sequence](TASK_BREAKDOWN.md) tracks P01 through P12.
- [Ownership](FILE_OWNERSHIP.md) defines the edit boundary. Pushkar selected the existing feature branch for this work.
- [Integration guide](INTEGRATION_GUIDE.md) contains the common contract, independent setup and production handoff.
- [Test gates](TESTING_AND_ACCEPTANCE.md) define proof for acceptance.
- [Implementation log](IMPLEMENTATION_LOG.md) records decisions, blockers and test evidence.

Use the [team overview](../TEAM_IMPLEMENTATION_OVERVIEW.md) to coordinate dependencies. Roadmap numbers refer to future production integration. Local work may use contract fixtures while upstream modules are pending.
