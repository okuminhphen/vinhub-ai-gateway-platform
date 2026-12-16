"""Persistence for the policy advisor. Connections are owned by the caller."""

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal

from psycopg import Connection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from src.evaluation.advisor.chat import ChatModelCall
from src.gateway.adapters.litellm_provider import official_vendor
from src.models.policy_optimization import Decision, Preference, Preferences, Proposal
from src.policy.store import PolicyError, not_found


def conflict(code: str, message: str) -> PolicyError:
    return PolicyError(409, code, message)


class OptimizationStore:
    def __init__(self, conn: Connection[DictRow], app_id: str):
        self.conn = conn
        self.app_id = app_id

    def lock(self) -> None:
        self.conn.execute("SELECT pg_advisory_xact_lock(136, hashtext(%s))", (self.app_id,))

    def preference(self) -> Preference:
        row = self.conn.execute("""
            SELECT version, actor_id, created_at, settings FROM f05_app_preferences
            WHERE application_id = %s ORDER BY version DESC LIMIT 1
        """, (self.app_id,)).fetchone()
        if row is None:
            return Preference()
        return Preference.model_validate({**row.pop("settings"), **row})

    def save_preference(self, actor: str, expected: int, settings: Preferences) -> Preference:
        self.lock()
        if self.preference().version != expected:
            raise conflict("PREFERENCE_STALE", "App preferences have changed.")
        row = self.conn.execute("""
            INSERT INTO f05_app_preferences (application_id, version, actor_id, settings)
            VALUES (%s, %s, %s, %s) RETURNING version, actor_id, created_at
        """, (self.app_id, expected + 1, actor, Jsonb(settings.model_dump(mode="json")))).fetchone()
        return Preference(**settings.model_dump(), **row)

    def save_proposal(self, proposal: Proposal, fingerprint: str, is_stale: Callable[[Proposal], bool]) -> tuple[Proposal, bool]:
        self.lock()
        existing = self.conn.execute("""
            SELECT id FROM f05_policy_proposals
            WHERE application_id = %s AND fingerprint = %s AND status = 'pending_review'
        """, (self.app_id, fingerprint)).fetchone()
        if existing is not None:
            pending = self.proposal(existing["id"])
            if not is_stale(pending):
                return pending, False
            self.mark_stale(pending.id)
        self.conn.execute("""
            INSERT INTO f05_policy_proposals (application_id, id, fingerprint, payload)
            VALUES (%s, %s, %s, %s)
        """, (self.app_id, proposal.id, fingerprint, Jsonb(proposal.model_dump(mode="json"))))
        return proposal, True

    def mark_stale(self, proposal_id: str) -> None:
        self.conn.execute("""
            UPDATE f05_policy_proposals SET status = 'stale'
            WHERE application_id = %s AND id = %s AND status = 'pending_review'
        """, (self.app_id, proposal_id))

    def proposal(self, proposal_id: str) -> Proposal:
        row = self.conn.execute("""
            SELECT p.status, p.payload, d.response FROM f05_policy_proposals p
            LEFT JOIN f05_policy_decisions d ON d.application_id = p.application_id AND d.proposal_id = p.id
            WHERE p.application_id = %s AND p.id = %s
        """, (self.app_id, proposal_id)).fetchone()
        if row is None:
            raise not_found("policy proposal")
        return Proposal.model_validate({**row["payload"], "status": row["status"], "decision": row["response"]})

    def proposals(self, limit: int, cursor: str | None, status: str | None) -> list[Proposal]:
        if cursor is not None:
            self.proposal(cursor)
        rows = self.conn.execute("""
            SELECT p.id FROM f05_policy_proposals p
            WHERE p.application_id = %s AND (%s::text IS NULL OR status = %s)
              AND (%s::text IS NULL OR (p.created_at, p.id) < (
                  SELECT created_at, id FROM f05_policy_proposals WHERE application_id = %s AND id = %s))
            ORDER BY p.created_at DESC, p.id DESC LIMIT %s
        """, (self.app_id, status, status, cursor, self.app_id, cursor, limit))
        return [self.proposal(row["id"]) for row in rows]

    def replay_decision(self, proposal_id: str, actor: str, key: str, digest: str) -> Decision | None:
        row = self.conn.execute("""
            SELECT proposal_id, input_hash, response FROM f05_policy_decisions
            WHERE application_id = %s AND actor_id = %s AND idempotency_key = %s
        """, (self.app_id, actor, key)).fetchone()
        if row is None:
            return None
        if row["proposal_id"] != proposal_id or row["input_hash"] != digest:
            raise conflict("IDEMPOTENCY_CONFLICT", "The idempotency key was used for another decision.")
        return Decision.model_validate(row["response"])

    def decide(self, proposal_id: str, decision: Decision, key: str, digest: str) -> None:
        self.conn.execute("""
            INSERT INTO f05_policy_decisions
                (application_id, proposal_id, actor_id, idempotency_key, input_hash, response)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (self.app_id, proposal_id, decision.actor_id, key, digest, Jsonb(decision.model_dump(mode="json"))))
        self.conn.execute("""
            UPDATE f05_policy_proposals SET status = %s WHERE application_id = %s AND id = %s
        """, ("draft_created" if decision.draft_version else "dismissed", self.app_id, proposal_id))

    def claim_analysis(self, period: datetime, owner: str) -> bool:
        row = self.conn.execute("""
            INSERT INTO f05_optimization_analysis
                (application_id, period_start, status, owner, lease_until, attempts)
            VALUES (%s, %s, 'running', %s, statement_timestamp() + interval '5 minutes', 1)
            ON CONFLICT (application_id, period_start) DO UPDATE SET
                status = 'running', owner = EXCLUDED.owner, lease_until = EXCLUDED.lease_until,
                attempts = f05_optimization_analysis.attempts + 1
            WHERE f05_optimization_analysis.status IN ('running', 'failed')
                AND f05_optimization_analysis.lease_until <= statement_timestamp()
                AND f05_optimization_analysis.attempts < 3
            RETURNING owner
        """, (self.app_id, period, owner)).fetchone()
        return row is not None

    def finish_analysis(self, period: datetime, owner: str, status: str, outcome: dict) -> bool:
        result = self.conn.execute("""
            UPDATE f05_optimization_analysis SET status = %s, outcome = %s,
                owner = NULL, lease_until = statement_timestamp() + interval '15 minutes'
            WHERE application_id = %s AND period_start = %s AND owner = %s
                AND status = 'running' AND lease_until > statement_timestamp()
        """, (status, Jsonb(outcome), self.app_id, period, owner))
        return result.rowcount == 1

    def chat(self, actor: str, session_id: str, *, lock: bool = False) -> dict:
        sql = """
            SELECT id AS session_id, expires_at, messages FROM f05_policy_chat_sessions
            WHERE application_id = %s AND actor_id = %s AND id = %s AND expires_at > statement_timestamp()
        """
        row = self.conn.execute(sql + (" FOR UPDATE" if lock else ""), (self.app_id, actor, session_id)).fetchone()
        if row is None:
            raise not_found("policy chat")
        return row

    def open_chat(self, actor: str, session_id: str) -> None:
        self.conn.execute("""
            INSERT INTO f05_policy_chat_sessions (application_id, actor_id, id, expires_at)
            VALUES (%s, %s, %s, statement_timestamp() + interval '30 days')
        """, (self.app_id, actor, session_id))

    def delete_chat(self, actor: str, session_id: str) -> None:
        self.chat(actor, session_id, lock=True)
        self.conn.execute("""
            DELETE FROM f05_policy_chat_sessions WHERE application_id = %s AND actor_id = %s AND id = %s
        """, (self.app_id, actor, session_id))

    def replay_turn(self, actor: str, key: str, digest: str) -> dict | None:
        row = self.conn.execute("""
            SELECT session_id, input_hash, response,
                claimed_at <= statement_timestamp() - interval '90 seconds' AS expired
            FROM f05_policy_chat_turns
            WHERE application_id = %s AND actor_id = %s AND idempotency_key = %s
        """, (self.app_id, actor, key)).fetchone()
        if row is None:
            return None
        if row["input_hash"] != digest:
            raise conflict("IDEMPOTENCY_CONFLICT", "The idempotency key was used for another message.")
        self.chat(actor, row["session_id"])
        if row["response"] is None:
            if row["expired"]:
                self.conn.execute("""
                    DELETE FROM f05_policy_chat_turns
                    WHERE application_id = %s AND actor_id = %s AND idempotency_key = %s
                """, (self.app_id, actor, key))
                return {"resume_session": row["session_id"]}
            raise conflict("CHAT_IN_PROGRESS", "This message is already being processed.")
        return row["response"]

    def claim_turn(self, actor: str, session_id: str, key: str, digest: str) -> datetime:
        pending = self.conn.execute("""
            SELECT 1 FROM f05_policy_chat_turns WHERE application_id = %s AND actor_id = %s AND session_id = %s
                AND response IS NULL AND claimed_at > statement_timestamp() - interval '90 seconds' LIMIT 1
        """, (self.app_id, actor, session_id)).fetchone()
        if pending:
            raise conflict("CHAT_IN_PROGRESS", "Wait for the current reply before sending another message.")
        row = self.conn.execute("""
            INSERT INTO f05_policy_chat_turns (application_id, actor_id, session_id, idempotency_key, input_hash)
            VALUES (%s, %s, %s, %s, %s) RETURNING claimed_at
        """, (self.app_id, actor, session_id, key, digest)).fetchone()
        return row["claimed_at"]

    def release_turn(self, actor: str, session_id: str, key: str, claimed_at: datetime) -> None:
        self.conn.execute("""
            DELETE FROM f05_policy_chat_turns
            WHERE application_id = %s AND actor_id = %s AND session_id = %s AND idempotency_key = %s
                AND claimed_at = %s AND response IS NULL
        """, (self.app_id, actor, session_id, key, claimed_at))

    def _catalog_chat_price(self, model_id: str, at: datetime) -> tuple[Decimal, Decimal] | None:
        rows = self.conn.execute("""
            SELECT p.base_url, p.secret_ref, price.price_in, price.price_out
            FROM models m JOIN providers p ON p.id = m.provider_id
            JOIN LATERAL (
                SELECT price_in, price_out FROM model_prices
                WHERE model_id = m.id AND effective_from <= %s
                ORDER BY effective_from DESC, id DESC LIMIT 1
            ) price ON true
            WHERE m.model_name = %s AND m.enabled AND p.status = 'active'
        """, (at, model_id)).fetchall()
        prices = {(row["price_in"], row["price_out"]) for row in rows
                  if official_vendor(row["base_url"], row["secret_ref"], model_id) == "openai"}
        return next(iter(prices)) if len(prices) == 1 else None

    def record_model_calls(
        self, actor: str, session_id: str, key: str, claimed_at: datetime, model_id: str,
        calls: list[ChatModelCall], classifier_price: tuple[Decimal, Decimal] | None,
    ) -> Decimal | None:
        if not calls:
            return Decimal(0)
        # Keep the same lock order as finish_turn and the session's cascading delete.
        self.chat(actor, session_id, lock=True)
        scope = (self.app_id, actor, session_id, key)
        claimed = self.conn.execute("""
            SELECT 1 FROM f05_policy_chat_turns
            WHERE (application_id, actor_id, session_id, idempotency_key) = (%s, %s, %s, %s)
                AND claimed_at = %s AND response IS NULL
            FOR UPDATE
        """, (*scope, claimed_at)).fetchone()
        if not claimed:
            raise conflict("CHAT_IN_PROGRESS", "This message was reclaimed. Retry the same request.")
        previous = self.conn.execute("""
            SELECT coalesce(max(call_number), 0) AS n, coalesce(sum(cost_usd), 0) AS total,
                   count(*) = count(cost_usd) AS complete
            FROM f05_policy_chat_model_calls
            WHERE (application_id, actor_id, session_id, idempotency_key) = (%s, %s, %s, %s)
        """, scope).fetchone()

        total = previous["total"]
        complete = previous["complete"]
        for number, call in enumerate(calls, previous["n"] + 1):
            cost = None
            if call.prompt_tokens is not None and call.completion_tokens is not None:
                price = classifier_price or self._catalog_chat_price(model_id, call.dispatched_at)
                if price is not None:
                    cost = (call.prompt_tokens * price[0] + call.completion_tokens * price[1]) / Decimal(1_000_000)
            if cost is None:
                complete = False
            else:
                total += cost
            self.conn.execute("""
                INSERT INTO f05_policy_chat_model_calls (
                    application_id, actor_id, session_id, idempotency_key, call_number, model_id, dispatched_at,
                    status, finish_reason, latency_ms, prompt_tokens, completion_tokens, reasoning_tokens, cost_usd, tools
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (*scope, number, model_id, call.dispatched_at, call.status, call.finish_reason, call.latency_ms,
                  call.prompt_tokens, call.completion_tokens, call.reasoning_tokens, cost, call.tools))
        return total if complete else None

    def finish_turn(
        self, actor: str, session_id: str, key: str, claimed_at: datetime, message: str, turn: dict,
    ) -> None:
        session = self.chat(actor, session_id, lock=True)
        updated = self.conn.execute("""
            UPDATE f05_policy_chat_turns SET response = %s
            WHERE application_id = %s AND actor_id = %s AND idempotency_key = %s AND claimed_at = %s
                AND response IS NULL
        """, (Jsonb(turn), self.app_id, actor, key, claimed_at))
        if not updated.rowcount:
            raise conflict("CHAT_IN_PROGRESS", "This message was reclaimed. Retry the same request.")
        history = [*session["messages"], {"role": "user", "content": message}, {"role": "assistant", **turn}]
        self.conn.execute("""
            UPDATE f05_policy_chat_sessions SET messages = %s
            WHERE application_id = %s AND actor_id = %s AND id = %s
        """, (Jsonb(history[-24:]), self.app_id, actor, session_id))
