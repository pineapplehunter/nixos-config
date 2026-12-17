# Pi subagent launcher

```text
pi-subagent <name> <directory> <prompt_file> [--profile <preset>]
            [--resume] [--context <text>]
            [--inherit-resources|--no-inherit-resources]
```

Home Manager packages `launcher.py` with `pkgs.writers.writePython3Bin` (including
build-time flake8 linting), substitutes only the RPC runner path, and puts it directly in
`sandboxTools`. Commands run by binary
name using the inherited parent PATH. There is no CLI-specific wrapper.

Run `pi-update` before launching subagents. The workflow skill is in
`skills/personal/subagents/SKILL.md` in the Pi-managed `pi-customizations` package.

## Optional resource isolation

By default, children load the parent's configured/discovered extensions and
skills and inherit the writable `/run/pi-shared` mount when available.
**Do not use `--no-inherit-resources` by default.** Use it when an inherited
tool, extension, skill, or shared file would interfere with the objective—for
example, to test Pi's tools in isolation or review a skill without loading it
first:

```bash
pi-subagent review-skill /tmp/review-workspace /tmp/review-task.md \
  --no-inherit-resources
```

Every child explicitly loads the Pi-managed package's public
`extensions/pueue-tool/index.ts` and private `extensions/subagent-pueue/index.ts`
adapter. Normal discovery deduplicates canonical extension paths. With this
flag the launcher also passes `--no-extensions --no-skills`, but retains both
explicit extensions. A `codex-host/...` preset also explicitly loads the pinned
`extensions/codex-host/index.ts` in either mode. Run the updater to install
these paths; missing required files fail launch. The runner requires both `pueue-notifications` and
`subagent-pueue-status` commands before sending the initial prompt.

Built-in tool selection, authentication, model/thinking settings, project
instructions, prompts, and themes are unchanged. Pi's built-in inline helpers
(such as its `llama` command) can still load; the flags suppress discovered and
configured resources, not those built-ins. Configured packages are still
resolved by Pi. This flag suppresses discovery and omits the shared workspace
mount; it is not package removal or a filesystem/credential security boundary. Except for the explicit extensions
above, custom tools/providers supplied by extensions are unavailable in this
mode; use normal inheritance if needed.

The flag is forwarded to the queued worker and saved in the resume JSON.
Use `--inherit-resources` to override it. Switching modes does not erase
existing native conversation history. For a clean-reference evaluation, start a
fresh session and supply reference files in the workspace or task document.

## Host Codex preset handoff

Start broker-enabled plain `pi` and use `/subagents` to explicitly choose a
`codex-host/<model>` preset. No CLI account or socket path is needed. The
launcher accepts only the normal wrapper's `PI_CODEX_HOST_SOCKET` pointing to
`/run/pi-codex-host/broker.sock`. It checks the socket at submission and again
in the queued worker. An internal boolean marks the authorization in the
queued command; no credential, route or socket override is stored in session
metadata. Only the socket inode is mounted read-only, not its directory;
non-`codex-host` presets do not receive it. Host broker account files are not
mounted. Existing Pi settings and independent Pi logins still follow the
ordinary resource-overlay rules below.

A fresh brokered child does not inherit the parent's `/codex-route` selection
or saved default. It uses the broker's default route (Auto with both accounts,
otherwise the available single-account route). The sandbox masks
`codex-route-default` without modifying the parent file. A brokered resume can
restore the **child's own** route from its native history. Mounting only the
socket inode means a running worker may lose access if the host replaces the
socket; resume from a fresh parent sandbox if needed.

Each launch or resume snapshots the parent's Fast preference at submission.
The child checks its own model and route and stays on standard speed if Fast
can't be verified. A dated `/fast default YYYY-MM-DD` keeps its expiry in the
child. Turning Fast off with `/fast` in the parent also opts out its future
children for that session. Other providers are unaffected.

No presets are rewritten. To resume with a different model, configure it in
`/subagents` and supply `--profile <preset>`.

## SIMA: Single Instruction, Multiple Agents

**SIMA is the recommended pattern for parallel agents with similar context but
different jobs.** Give every agent the same task file containing common
requirements and named jobs, then select its job with `--context` (`-c`). Keep
workspaces and sessions independent; the parent integrates results.

Just as SIMT (Single Instruction, Multiple Threads) uses a common program with
per-thread data, SIMA uses a common instruction document with per-agent roles.
This is a conceptual analogy, not GPU-style synchronized execution: agents may
follow different steps, and shared instructions do not imply shared writable
state. Use separate task files for unrelated contexts.

See the skill's SIMA section for concrete launch examples.

## Native sessions and resume JSON

A new launch generates a native Pi session ID. Each submission saves its
resume metadata in `WORKSPACE/.subagent/resume.json` and prints the queued task
number (for example, `Subagent "review" queued at task 7`):

```bash
pi-subagent review "$job/work" "$job/task.md"
# After that run finishes, from the same original project directory:
pi-subagent review "$job/work" "$job/follow-up.md" --resume
```

`--resume` reads `WORKSPACE/.subagent/resume.json`. The follow-up file can be elsewhere.

The file records the original cwd, model selection, context, resource mode,
and session and task IDs. The transcript stays in `sessions/`. Supply the
label and workspace on every invocation.
If replacing a finished workspace, move its `.subagent/` directory into the
new workspace. Use an explicit `--context` to change the assignment. A fresh
launch requires a workspace without `.subagent/`. Only resume trusted state.

Session state lives in `WORKSPACE/.subagent/`:

```text
control.lock
execution.lock
resume.json
sessions/        # Native Pi JSONL conversation files
prompt.md        # Snapshot; the supplied task file stays where it is
response.md
tmp/
```

The launcher supplies `--session-dir` and `--session-id` to Pi. A resume must find
an existing native session in `.subagent/sessions/`. Moving `.subagent/` to a
replacement workspace or changing the label does not change the session.
Always invoke from the same original project directory; resume JSON enforces
that cwd. The resume JSON alone is not a backup.

Control operations use flock. A separate lock is held while Bubblewrap runs.
Queued/running/paused Pueue tasks are matched by a session-specific label prefix,
preventing concurrent reuse without persisted task metadata. There is no status
or cleanup command. Inspect tasks with Pueue and remove finished state using
`rm -rf -- WORKSPACE/.subagent`. Pueue task records are separate.

## Sandbox

Bubblewrap starts with an empty root, mounts the supplied workspace at the
original project path, exposes the read-only Nix store and untrusted Nix daemon
proxy, inherits whole read-only `/etc`, `/bin`, and `/usr` mounts from the
parent sandbox, and provides private tmp and runtime directories. The
configured UPKI cache is mounted read-only, so inherited `curl-upki` can check
revocation without writing to the host cache.
Networking and environment/PATH are inherited. The supplied project is trusted by default.

`~/.pi` and any custom agent directory outside it are writable `--tmp-overlay`
mounts. Existing settings/auth and package files remain available. Extensions
and skills load normally unless `--no-inherit-resources` is supplied. Upper-layer
changes vanish on exit and never modify the parent. In contrast, changes in
`/run/pi-shared` are shared immediately and persist across launches.
Nix-store symlink targets remain immutable unless copied into the writable
resource overlay. Parent session directories are hidden with tmpfs, and only
child session storage is bound persistently. The launcher explicitly unsets
inherited `PUEUE_CONFIG_PATH` and `PI_PUEUE_NOTIFY_DIR` with Bubblewrap's
`--unsetenv`; it neither copies a config nor starts pueued. The public extension
creates a fresh private daemon/config/callback/tempdir for each interactive/RPC
Pi process and exports those variables for subsequent commands. Print/JSON mode
starts no daemon. Reload/new/resume/fork in the same process preserve the daemon;
quit kills tasks/daemon and removes its tempdir. Desktop service sockets and the
parent Pueue socket are not mounted; no inherited config/host queue is attached.
Inside the stock wrapper workers mount a separate filtered D-Bus listener for
`PiRemoteTicket1.RequestTicket` and `PiRemoteTicket1.GetWebSocketURL` only. This lets configured Pi Remote
workers register independently without access to parent-only bus services.

## Prompt and results

The task file is copied unchanged to `prompt.md` and sent as an RPC prompt by
`runner.py`. `--append-system-prompt` supplies fixed environment/reporting instructions
separately, so the task file need not describe the sandbox or report location.
Optional `--context` (`-c`) adds literal per-worker context to those system
instructions without modifying the task file. This permits independent agents
to share a task document while receiving different assignments. Context is
forwarded to the queued worker and saved in the resume JSON; an explicit
`--context` overrides it.

The runner uses persistent `pi --mode rpc`, not single-shot `--print`. The
public `pueue-tool/index.ts` extension owns the process-private Pueue runtime.
The public extension starts a turn while idle or queues a follow-up while busy.
The private `subagent-pueue/index.ts` adapter supplies subagent formatting and
child shutdown. Agents end responses naturally when waiting; there are no
watch/yield tools.

Before settlement the core reconciles authoritative Pueue status, so a late
callback cannot cause premature exit. It tracks notifications included in model
context and marks them processed after a completed run. The adapter requests RPC
shutdown only after the core reports all results processed and Pi is settled.
It emits `pueue-subagent-exit` with `{success,error}` before shutting down the
child; the runner requires explicit successful settlement.
Provider errors, aborts, daemon-check failures, and extension failures cause a
nonzero runner exit rather than successful completion. The runner validates
that the extension is loaded and continuously drains JSONL stdout. Pueue captures
the runner's stdout and stderr in the task log. Use `/pueue-logs` for readable
activity or `pueue log --full TASK_ID` for raw output. Each run has its own
log until the task is cleaned. The native session can be resumed;
`WORKSPACE/.subagent/response.md` is the latest report. Archive it before
resuming: the launcher clears it for the next run.

Those instructions describe overlays, native sessions, private Pueue, changed
workspace scope, relative changed-file paths, test results, missing-input
requests, and the worker’s report at `/run/pi-subagent/response.md`. The
launcher masks `.subagent/` in the worker’s project mount and exposes only
the needed state at separate paths. Nested agents are prohibited by guidance,
not by an execution security boundary.

On success, the completion message points to the report if one was written.
On failure, check the task log. A successful task's log includes a full resume
command. Resuming reuses native history; the parent's transcript is not copied.
Pueue calls the launcher with `--run`, an internal worker argument documented in
a separate help section. It executes the child instead of submitting another
task. Pueue retains the original project's working directory, so no project-path
argument is needed.

## Model presets and UI

Run `/subagents` in Pi to add/edit named presets (for example `light` and
`deep`) and choose the default. The menu selects fully qualified provider/model
IDs and thinking levels separately. The terminal model picker follows Pi's
built-in picker: type to fuzzy-filter provider, model ID, or model name; use
arrow keys and Enter to select, or Escape to cancel. The scrolling list shows
at most ten models and shrinks for short terminals.
Each completed change is saved immediately;
cancelling a model/thinking dialog leaves that preset unchanged.
Use **Delete preset** to remove a preset after confirmation. Deleting the default
requires choosing a replacement unless it is the last preset. Cancelling that
choice keeps the preset. Deleting the last preset clears the default; configure
a new preset before launching another agent. Existing agents retain their saved
model/thinking selection.

At parent Pi startup, the extension validates the file and warns if it is
missing, empty, malformed, or has invalid presets/defaults. Validation does not
create or overwrite settings. Non-UI sessions and child agents skip the warning.

The launcher reads `$PI_CODING_AGENT_DIR/subagents.json` (normally
`~/.pi/agent/subagents.json`). `PI_CODING_AGENT_DIR` is required; there is no
fallback to another directory. Configure presets with `/subagents`.

Example for host Codex:

```json
{
  "defaultProfile": "light",
  "profiles": {
    "light": { "model": "codex-host/gpt-6.2-sol", "thinkingLevel": "low" },
    "deep": { "model": "codex-host/gpt-6.2-sol", "thinkingLevel": "high" }
  }
}
```

For a new launch, use `--profile deep` to select a preset or omit it to use
`defaultProfile`. Each preset must specify both `model` and `thinkingLevel`;
there are no separate CLI flags for them. Parent `PI_MODEL`, `PI_PROVIDER`,
`PI_REASONING_LEVEL`, `PI_SESSION_ID`, and `PI_SESSION_FILE` are not passed into
the child. Missing configuration and unknown presets cause an error. Launch
JSON includes the resolved selection.

The launcher saves the resolved model and thinking level in `resume.json`
and passes them to the queued worker, so editing a preset does not affect
already queued workers. Resume uses the selection in the supplied JSON unless
you choose a different preset with `--profile`.

The UI lists only models Pi reports available through configured credentials
in the current parent; quota and service availability are not checked.
Choosing a preset does not install a provider or supply credentials.
