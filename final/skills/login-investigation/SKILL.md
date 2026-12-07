---
name: login-investigation
description: Investigate suspicious sign-ins using LoginTrace's authentication-log evidence.
---

# Login Investigation

When asked to investigate suspicious sign-ins or repeated login failures:

1. Call the `find_suspicious_logins` MCP tool. Do not infer activity from memory or from unrelated tool output.
2. Explain that an alert is raised for at least three failed attempts from the same username and IP address within five minutes.
3. For each alert, report the username, source IP address, failed-attempt count, and every failed-attempt timestamp exactly as returned by the tool. Keep the failed-attempt count distinct from any later successful login.
4. If the tool returns a successful-login timestamp, report it as a subsequent success. Do not claim a success occurred when the tool did not return one.
5. Explain what triggered the alert using only the returned evidence. Do not state or imply that the account was compromised; the log alone does not establish that.
6. Suggest a concrete next check: ask the account owner to review their account's sign-in or security logs for the reported timestamps and source IP, and confirm whether they recognize the activity.
7. If there are no alerts, say no matching suspicious pattern was found in the available log. Do not imply that the account is safe or that no other suspicious activity exists.

Use concise, plain language. Preserve the tool's counts and timestamps accurately.
