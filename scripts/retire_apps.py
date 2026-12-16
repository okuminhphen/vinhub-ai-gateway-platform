"""Retire an explicitly dated application cohort while retaining F04 history."""

import argparse
from datetime import date, timedelta

from src.core.config import get_settings
from src.core.db import open_postgres


def retire_applications(conn, app_ids: list[str], *, reporting_app_ids: list[str] | None = None) -> list[str]:
    """Remove live objects in the caller's transaction. Preserve references and trace read grants."""
    if not app_ids:
        return []
    conn.execute("SELECT pg_advisory_xact_lock(135, 2)")
    conn.execute("SELECT id FROM applications WHERE id = ANY(%s) ORDER BY id FOR UPDATE", (app_ids,))
    if reporting_app_ids is not None:
        conn.execute("LOCK TABLE requests IN SHARE ROW EXCLUSIVE MODE")
        targets = conn.execute("""
            SELECT id FROM applications WHERE id = ANY(%s) AND status = 'active' ORDER BY id FOR SHARE
            """, (reporting_app_ids,)).fetchall()
        if set(reporting_app_ids) != {row["id"] for row in targets} or set(app_ids) & set(reporting_app_ids):
            raise ValueError("Every destination must be an active application outside the deletion cohort")
        has_traces = conn.execute("""
            SELECT 1 FROM requests WHERE COALESCE(reporting_application_id, application_id) = ANY(%s) LIMIT 1
            """, (app_ids,)).fetchone()
        if has_traces and not targets:
            raise ValueError("No active application remains to receive trace reporting")
        if targets:
            conn.execute("""
                WITH numbered AS (
                    SELECT id, row_number() OVER (ORDER BY created_at, id) AS position
                    FROM requests WHERE COALESCE(reporting_application_id, application_id) = ANY(%s)
                )
                UPDATE requests AS r
                SET reporting_application_id = (%s::text[])[1 + ((numbered.position - 1) %% %s)::int]
                FROM numbered WHERE r.id = numbered.id
                """, (app_ids, [row["id"] for row in targets], len(targets)))

    if conn.execute("""
        SELECT 1 FROM f05_routing_experiments
        WHERE application_id = ANY(%s) AND status = 'running'
        """, (app_ids,)).fetchone():
        raise ValueError("Stop active routing experiments for the selected applications first")
    if conn.execute("""
        SELECT 1 FROM guardrail_policies p JOIN guardrail_active_policy a ON a.policy_id = p.id
        WHERE p.application_id = ANY(%s) AND NOT (a.application_id = ANY(%s))
        """, (app_ids, app_ids)).fetchone():
        raise ValueError("A selected app owns a guardrail still assigned to an app outside the cohort")

    policies = conn.execute("""
        SELECT p.id, p.name FROM routing_policies p
        WHERE EXISTS (SELECT 1 FROM routing_policy_versions v WHERE v.policy_id = p.id)
          AND NOT EXISTS (
              SELECT 1 FROM routing_policy_versions v WHERE v.policy_id = p.id
              AND NOT COALESCE(v.snapshot_config->>'application_id' = ANY(%s), false)
          )
          AND NOT EXISTS (
              SELECT 1 FROM f03_active_policy a JOIN routing_policy_versions v ON v.version = a.version
              WHERE v.policy_id = p.id AND NOT COALESCE(a.application_id = ANY(%s), false)
          )
          AND NOT EXISTS (
              SELECT 1 FROM f05_routing_experiments e
              WHERE e.status = 'running' AND NOT (e.application_id = ANY(%s))
              AND p.id IN (e.manifest->>'policy_id', e.manifest->'a'->>'policy_id', e.manifest->'b'->>'policy_id')
          )
          AND NOT EXISTS (
              SELECT 1 FROM requests r JOIN routing_policy_versions v ON v.version = r.policy_version_id
              WHERE v.policy_id = p.id AND NOT (r.application_id = ANY(%s))
          )
        ORDER BY p.id
        """, (app_ids, app_ids, app_ids, app_ids)).fetchall()

    conn.execute("""
        INSERT INTO trace_application_readers (application_id, user_id)
        SELECT application_id, user_id FROM application_members
        WHERE application_id = ANY(%s) AND can_read
        ON CONFLICT DO NOTHING
        """, (app_ids,))
    conn.execute("""
        INSERT INTO alert_threshold_versions (threshold_id, version, threshold, window_hours, enabled, effective_from)
        SELECT t.id, last.version + 1, last.threshold, last.window_hours, false,
               GREATEST(statement_timestamp(), last.effective_from + interval '1 microsecond')
        FROM alert_thresholds t CROSS JOIN LATERAL (
            SELECT version, threshold, window_hours, enabled, effective_from
            FROM alert_threshold_versions WHERE threshold_id = t.id ORDER BY version DESC LIMIT 1
        ) last
        WHERE t.application_id = ANY(%s) AND last.enabled
        """, (app_ids,))
    conn.execute("DELETE FROM f04_alert_destinations WHERE application_id = ANY(%s)", (app_ids,))
    conn.execute("DELETE FROM api_keys WHERE application_id = ANY(%s)", (app_ids,))
    conn.execute("DELETE FROM application_members WHERE application_id = ANY(%s)", (app_ids,))
    conn.execute("DELETE FROM f05_app_preferences WHERE application_id = ANY(%s)", (app_ids,))
    conn.execute("DELETE FROM f03_active_policy WHERE application_id = ANY(%s)", (app_ids,))
    conn.execute("DELETE FROM guardrail_active_policy WHERE application_id = ANY(%s)", (app_ids,))
    conn.execute("""
        DELETE FROM guardrail_policy_versions
        WHERE policy_id IN (SELECT id FROM guardrail_policies WHERE application_id = ANY(%s))
        """, (app_ids,))
    conn.execute("DELETE FROM guardrail_policies WHERE application_id = ANY(%s)", (app_ids,))
    policy_ids = [row["id"] for row in policies]
    conn.execute("DELETE FROM routing_policy_versions WHERE policy_id = ANY(%s)", (policy_ids,))
    conn.execute("DELETE FROM routing_policies WHERE id = ANY(%s)", (policy_ids,))
    conn.execute("DELETE FROM applications WHERE id = ANY(%s)", (app_ids,))
    return [row["name"] for row in policies]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="start", type=date.fromisoformat)
    parser.add_argument("--through", required=True, type=date.fromisoformat)
    parser.add_argument("--app-id", action="append", default=[],
                        help="Approved application ID. Required for every selected app when applying.")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.start is not None and args.start > args.through:
        parser.error("--from must be on or before --through")
    with open_postgres(get_settings().database_url) as conn:
        conn.execute("SET LOCAL lock_timeout = '5s'")
        candidates = conn.execute("""
            SELECT id, name FROM applications
            WHERE (%s::date IS NULL OR created_at >= (%s::date::timestamp AT TIME ZONE 'Asia/Ho_Chi_Minh'))
              AND created_at < (%s::date::timestamp AT TIME ZONE 'Asia/Ho_Chi_Minh')
            ORDER BY created_at, id
            """, (args.start, args.start, args.through + timedelta(days=1))).fetchall()
        print("Applications in range:")
        for row in candidates:
            print(f"  {row['id']}  {row['name']}")
        if args.apply and not args.app_id:
            parser.error("Give one --app-id per approved application")
        candidates_by_id = {row["id"] for row in candidates}
        if set(args.app_id) - candidates_by_id:
            parser.error("An approved application ID is outside the selected cohort")
        selected = args.app_id or [row["id"] for row in candidates]
        destinations = conn.execute("""
            SELECT id, name FROM applications WHERE status = 'active' AND NOT (id = ANY(%s))
            ORDER BY id
            """, (selected,)).fetchall()
        policies = retire_applications(conn, selected, reporting_app_ids=[row["id"] for row in destinations])
        balances = conn.execute("""
            SELECT reporting_application_id, count(*) AS count
            FROM requests WHERE application_id = ANY(%s)
            GROUP BY reporting_application_id
            """, (selected,)).fetchall()
        assigned = {row["reporting_application_id"]: row["count"] for row in balances}
        for destination in destinations:
            print(destination["name"], assigned.get(destination["id"], 0), "reassigned requests")
        print("Routing policies:", ", ".join(policies) or "(none)")
        if not args.apply:
            conn.rollback()
        print(f"{'Deleted' if args.apply else 'Dry run rolled back'} {len(selected)} application(s)")


if __name__ == "__main__":
    main()
