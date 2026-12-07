import ipaddress
import json
from datetime import datetime, timedelta
from pathlib import Path

from fastmcp import FastMCP


mcp = FastMCP("auth-log-analyzer")
SAMPLE_LOG = Path(__file__).with_name("sample_auth.jsonl")


@mcp.tool
def summarize_auth_log() -> str:
    """Summarize the bundled sample authentication log.

    Use this tool to count successful and failed logins in sample_auth.jsonl.
    Lines with malformed JSON or invalid/missing fields are skipped and counted.
    """
    passed = 0
    failed = 0
    skipped = 0

    with SAMPLE_LOG.open(encoding="utf-8") as log_file:
        for line in log_file:
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                skipped += 1
                continue

            if not isinstance(record, dict):
                skipped += 1
                continue

            timestamp = record.get("timestamp")
            username = record.get("username")
            source_ip = record.get("source_ip")
            status = record.get("status")

            if (
                not isinstance(timestamp, str)
                or not isinstance(username, str)
                or not username.strip()
                or not isinstance(source_ip, str)
                or not isinstance(status, str)
                or status not in {"success", "failure"}
            ):
                skipped += 1
                continue

            try:
                parsed_timestamp = datetime.fromisoformat(
                    timestamp.replace("Z", "+00:00")
                )
                ipaddress.ip_address(source_ip)
            except ValueError:
                skipped += 1
                continue

            if (
                parsed_timestamp.tzinfo is None
                or parsed_timestamp.utcoffset() != timedelta(0)
            ):
                skipped += 1
                continue

            if status == "success":
                passed += 1
            else:
                failed += 1

    return f"Passed: {passed}\nFailed: {failed}\nSkipped: {skipped}"


@mcp.tool
def find_suspicious_logins() -> str:
    """Find bursts of failed logins from the same username and IP address.

    Use this read-only tool to detect three or more failures within five minutes.
    Malformed or invalid log lines are skipped. Each alert includes the failed
    timestamps and, when present, a success within five minutes of the last failure.
    """
    window = timedelta(minutes=5)
    events_by_identity: dict[
        tuple[str, str], list[tuple[datetime, str, str]]
    ] = {}

    with SAMPLE_LOG.open(encoding="utf-8") as log_file:
        for line in log_file:
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue

            if not isinstance(record, dict):
                continue

            timestamp = record.get("timestamp")
            username = record.get("username")
            source_ip = record.get("source_ip")
            status = record.get("status")

            if (
                not isinstance(timestamp, str)
                or not isinstance(username, str)
                or not username.strip()
                or not isinstance(source_ip, str)
                or not isinstance(status, str)
                or status not in {"success", "failure"}
            ):
                continue

            try:
                parsed_timestamp = datetime.fromisoformat(
                    timestamp.replace("Z", "+00:00")
                )
                ipaddress.ip_address(source_ip)
            except ValueError:
                continue

            if (
                parsed_timestamp.tzinfo is None
                or parsed_timestamp.utcoffset() != timedelta(0)
            ):
                continue

            events_by_identity.setdefault((username, source_ip), []).append(
                (parsed_timestamp, timestamp, status)
            )

    alerts = []
    for (username, source_ip), events in events_by_identity.items():
        events.sort(key=lambda event: event[0])
        failures = [event for event in events if event[2] == "failure"]
        start = 0

        while start + 2 < len(failures):
            end = start
            while (
                end < len(failures)
                and failures[end][0] - failures[start][0] <= window
            ):
                end += 1

            if end - start < 3:
                start += 1
                continue

            burst = failures[start:end]
            last_failure = burst[-1][0]
            alert = {
                "username": username,
                "ip_address": source_ip,
                "failed_attempt_count": len(burst),
                "failed_timestamps": [event[1] for event in burst],
            }
            successful_login = next(
                (
                    event
                    for event in events
                    if event[2] == "success"
                    and last_failure <= event[0] <= last_failure + window
                ),
                None,
            )
            if successful_login is not None:
                alert["successful_login_timestamp"] = successful_login[1]

            alerts.append(alert)
            start = end

    return json.dumps(alerts, indent=2)


if __name__ == "__main__":
    mcp.run(transport="stdio")
