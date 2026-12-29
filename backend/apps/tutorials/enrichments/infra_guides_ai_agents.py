"""AI and agents guides: production depth."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "how-llm-agents-work-loop-tools-memory": Entry(
        explain="""The toy loop in this guide becomes a production agent by adding contracts, limits and records.

#### The exchange with a real model
Model APIs with tool use take the conversation plus a list of tools, each with a name, description and JSON Schema for arguments. The reply is either text or one or more structured tool calls, each with an identifier. Your code executes them and sends results back tied to those identifiers. Parsing tool requests out of free text with regular expressions is fragile; use the structured interface where available.

#### Errors are information
When a tool fails, return the error to the model as the result ("no such host web09; known hosts are web01, web02"). A good message lets it correct itself; a crash ends the run and a bare "failed" invites the same call again.

#### Managing context
Every turn resends the history, so cost grows as the run lengthens. Truncate large tool output to what matters, summarise old turns, and keep the goal and constraints verbatim. Long-term memory is an ordinary store (files, database) that the agent reads through a tool, with the same access control as any data.

#### Limits and recovery
Cap steps, wall time and tokens. Give actions idempotency, because a retried run must not restart a service twice. Persist the history so a run can resume after a crash. Require approval for destructive steps, and treat all tool output as untrusted text that may contain instructions.""",
        diagram="""user goal
   v
[history] -> model -> text? ----------------------------> final answer
   ^           |
   |           +-> tool calls (id, name, args)
   |                    -> validate schema -> authorise -> execute (timeout)
   +---- results or error text, matched by id <-----------+
   guards: max steps, max tokens, approval, trace log""",
        example="""**A disk-space agent.** Tools: `disk_usage(host)`, `largest_files(host, path)` and `delete_logs(host, path)` which needs approval. The goal is "web01 is at 95 percent".

Illustrative output (not captured from a live system):

```bash
$ python3 agent.py "free space on web01"
call 1 disk_usage host=web1        -> error: unknown host 'web1', known: web01, web02
call 2 disk_usage host=web01       -> / 95% used
call 3 largest_files host=web01    -> /var/log/app/debug.log 41G
call 4 delete_logs (needs approval) -> waiting
```

The first call failed usefully and the model corrected the name. Before approving, a person notices the file is being written to by a running process: deleting it would not free the space until the process closes it. The right action is to rotate or truncate the log and fix the debug level. Encode that lesson in the tool (a `rotate_log` tool that does it safely) instead of hoping the model remembers.""",
        commands="""jq -r 'select(.type=="tool_call") | .name' trace.jsonl | sort | uniq -c   # tool use per run
jq 'select(.type=="tool_result" and .is_error)' trace.jsonl               # what failed and why
jq -s 'map(.input_tokens // 0) | add' trace.jsonl                         # total input tokens of a run
lsof +L1                                   # deleted files still held open (space not yet freed)
df -h /var/log; du -sh /var/log/* | sort -h | tail -3                     # evidence an agent tool should return
timeout 30 ./tool.sh                       # bound every tool's run time""",
        failures=(
            ("The agent loops on the same failing call", "Trace shows identical arguments and a vague error", "Return specific error messages and stop after repeated identical calls"),
            ("Costs grow sharply on long tasks", "Input tokens per turn across the run", "Truncate tool output and summarise older history"),
            ("It claims success although the action failed", "Compare the answer with the tool results", "Verify the outcome with a read tool before reporting it"),
            ("A crash mid-run repeats an action on restart", "Look for the same side effect twice", "Persist history and make actions idempotent"),
        ),
        real="An operations agent runs as a service with its own identity and narrowly scoped credentials from the secrets manager. Its tools wrap existing interfaces: Prometheus queries for evidence, the ticket API for notes, a pipeline trigger for changes, so CI and approvals still apply. Traces go to central logging for audit, and dashboards follow success rate, steps, tokens and refused approvals. Teams start with read-only diagnosis that drafts an explanation for on-call, and add actions one at a time after replaying past incidents as tests.",
        quiz=(
            ("What should a failing tool return to the model?", "A specific error it can act on", ("An empty result", "A success message", "The whole system log"), "Good errors let the next call be better."),
            ("Why does a long agent run cost more per step?", "The growing history is sent again each turn", ("The model slows down with age", "Tools charge per byte of code", "The GPU memory leaks"), "Trim and summarise."),
            ("Where is the security boundary in an agent?", "In the code and permissions that decide what a tool call may do", ("In the wording of the prompt", "In the model's good intentions", "In the chat window"), "The model only asks."),
        ),
    ),
    "mcp-connecting-tools-to-models": Entry(
        explain="""The real protocol adds a lifecycle, transports and authorisation around the two calls shown in the toy version.

#### Roles
A **host** application (an editor, a chat app, an agent service) runs one **client** per **server** connection. The model never speaks MCP; the host translates the server's tool list into the model's tool format and routes calls.

#### Messages
MCP uses JSON-RPC 2.0. A connection begins with `initialize`, where both sides state protocol version and capabilities, followed by an `initialized` notification. Then `tools/list`, `tools/call`, `resources/list`, `resources/read`, `prompts/list` and `prompts/get`. A tool result carries content and can set `isError`, which is different from a protocol error.

#### Transports
**stdio:** the host starts the server as a local process and exchanges messages on standard input and output. Logs must go to standard error, or they corrupt the stream. **Streamable HTTP:** the server is a network service; it replaced the earlier HTTP with SSE transport. Remote servers can use OAuth-based authorisation as the specification describes.

Protocol details change between dated specification revisions, so check which revision your SDK implements.

#### Security
A local server runs with your user's permissions: installing one is installing software. Tool descriptions and results are text the model reads and may obey. Do not pass a client's token through to other services; give the server its own narrowly scoped credential, and ask a person before destructive calls.""",
        diagram="""host app (model lives behind it)
  |- MCP client A --stdio--> local server: files (child process)
  |- MCP client B --HTTPS--> remote server: tickets (OAuth)

handshake: initialize -> result -> notifications/initialized
use:       tools/list -> tools/call {name, arguments} -> {content, isError}""",
        example="""**A server that "connects and then fails".** A small stdio server prints "starting up" with `print`. The client reads that line, expects JSON and reports a parse error.

Illustrative output (not captured from a live system):

```bash
$ printf '%s\\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}' | python3 server.py
starting up
{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-06-18","capabilities":{"tools":{}},"serverInfo":{"name":"tickets","version":"1.0"}}}
```

The first output line is not a JSON-RPC message. Send logging to standard error and the same probe shows only the response. Next, design the tools: `search_tickets(query)` and `add_comment(ticket_id, text)` are narrower and safer than `run_sql(statement)`. Give the server's database account read access plus the single insert it needs, so even a manipulated call cannot drop a table.""",
        commands="""npx @modelcontextprotocol/inspector python3 server.py   # interactive client to list and call tools
python3 server.py 2>server.log                          # stdout is protocol only; logs go to stderr
pip install mcp                                         # official Python SDK
ps -ef | grep -i mcp                                    # which server processes the host started
jq '.mcpServers' <client-config>.json                   # configured servers and their commands (file name varies by host)
curl -sI https://mcp.example.com/mcp                    # a protected remote server answers 401 without a token""",
        failures=(
            ("Client reports invalid JSON or the server disconnects at start", "Run the server by hand and look for text on standard output", "Send all logging to standard error"),
            ("Server configured but no tools appear", "Check the command path, environment and the host's server log", "Use absolute paths and supply required variables in the configuration"),
            ("Remote server returns 401", "Inspect the authentication challenge and token expiry", "Complete the OAuth flow and use a token issued for that server"),
            ("The model picks the wrong tool", "Read the names and descriptions as the model sees them", "Offer fewer, clearly described tools with strict argument schemas"),
        ),
        real="In a company, platform teams publish approved MCP servers for internal systems and discourage random downloads. Remote servers sit behind an API gateway, authenticate users through the identity provider so actions carry the person's own permissions, and write audit logs to the SIEM. Source lives in Git, CI tests each tool and scans dependencies, and containers are deployed like any service with secrets from a vault. A tool change is an API change: renaming arguments breaks agents that relied on them, so version and announce it.",
        quiz=(
            ("On the stdio transport, where must a server write its logs?", "Standard error", ("Standard output", "The request body", "The model prompt"), "Standard output carries protocol messages only."),
            ("Which component actually speaks MCP to a server?", "A client inside the host application", ("The model weights", "The end user's keyboard", "The GPU driver"), "The host relays between model and server."),
            ("Why is a local MCP server a security decision?", "It runs code on your machine with your permissions", ("It cannot use encryption", "It changes the model weights", "It needs a public IP"), "Treat it like installing software."),
        ),
    ),
    "building-workflows-with-node-graph-automation": Entry(
        explain="""The thirty-line engine shows ordering. A production engine is mostly about what happens when something goes wrong.

#### Execution guarantees
Triggers such as webhooks are usually delivered **at least once**, and failed runs are retried, so the same event can be processed twice. Nodes with side effects need an idempotency key or a "have I done this" check. Timeouts must be set on every network call, retries should back off, and items that keep failing belong in a dead-letter list that someone reads.

#### State and scale
The engine stores the workflow definition, each execution and often its data. A single process is fine for a few flows; heavier use separates the trigger/API process from workers pulling executions from a queue (n8n's queue mode uses Redis). Large payloads should be passed as references, and execution history needs a retention setting or the database grows without limit.

#### Security
The automation server holds credentials for many systems, which makes it a high-value target. Store secrets in the engine's credential store or a vault, not in node parameters; keep n8n's encryption key safe, since saved credentials cannot be decrypted without it. Verify webhook signatures, restrict who can edit flows (a code node runs code), and keep the editor off the public internet.

#### Change management
Export workflows as files into Git, review changes, and promote from a test instance to production.""",
        diagram="""webhook -> verify signature -> dedupe (event id) -> enrich -> IF severity
                                                             |yes        |no
                                                      create ticket     log
                                                             |
                                                  error edge -> retry -> dead letter""",
        example="""**Duplicate tickets from one alert.** A monitoring webhook starts a flow that creates a ticket. The ticket API is slow, the sender times out and sends the alert again, and two tickets appear.

The fix has two parts. Respond to the webhook quickly and do the work afterwards, and record the alert's fingerprint before creating anything.

Illustrative output (not captured from a live system):

```bash
$ python3 flow.py alert.json
fingerprint=ab12 new=yes -> ticket created
$ python3 flow.py alert.json
fingerprint=ab12 new=no -> skipped duplicate
```

The lookup and insert must be atomic (a unique constraint in a database), or two copies arriving together both see "new". If ticket creation fails after the fingerprint is stored, mark it failed so a retry is allowed. Test this by sending the same payload twice on purpose; it is the case that happens in production and rarely in a demo.""",
        commands="""docker run -it --rm -p 5678:5678 -v n8n_data:/home/node/.n8n docker.n8n.io/n8nio/n8n   # local trial instance
curl -s -X POST http://localhost:5678/webhook-test/alerts -H 'Content-Type: application/json' -d '{"alert":"disk","host":"web01"}'   # fire a test event
docker logs <container> --since 10m | grep -i error     # engine and node errors
n8n export:workflow --all --output=workflows.json       # keep definitions in Git (run inside the container)
openssl dgst -sha256 -hmac "$SECRET" payload.json       # reproduce an HMAC signature to check verification
df -h; docker system df -v | grep n8n_data              # growth of stored executions""",
        failures=(
            ("The same action happens twice", "Compare event identifiers across the two executions", "Deduplicate on an event key with a unique constraint"),
            ("Flows silently stop running", "Check for failed executions and whether the workflow is active", "Add an error workflow and a heartbeat that alerts when no run occurs"),
            ("Saved credentials fail after moving the instance", "Check that the new instance has the same encryption key", "Restore the original encryption key with the database backup"),
            ("The database grows until the service fails", "Size of stored execution history", "Set execution data pruning and pass large files by reference"),
        ),
        real="Automation engines connect monitoring, ticketing, chat, identity and cloud APIs: an alert from Prometheus creates a ticket, posts to chat and starts a diagnostic pipeline. Treat the instance as production: deployed by Helm or Compose from Git, backed up, behind single sign-on, with its own service accounts holding least privilege. Changes to infrastructure should go through the existing CI and Terraform pipelines triggered by the flow, not direct API calls from a node. The recurring problem is flows nobody owns after their author leaves, so require an owner and review unused ones.",
        quiz=(
            ("Why must webhook-driven actions be idempotent?", "The same event can be delivered more than once", ("Webhooks arrive only once a day", "Nodes cannot read input twice", "Graphs must contain a cycle"), "Retries are normal behaviour."),
            ("Why is the automation server a high-value target?", "It holds credentials for many systems", ("It stores the GPU drivers", "It cannot be backed up", "It runs without a network"), "Protect and limit it accordingly."),
            ("What should happen to an item that keeps failing?", "Move it to a dead-letter list that someone reviews", ("Retry it forever without delay", "Delete it silently", "Stop all other workflows"), "Failures must stay visible."),
        ),
    ),
}
