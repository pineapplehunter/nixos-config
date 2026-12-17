# Pi host integration

Home Manager installs the Bubblewrap-wrapped `pi`, `pi-update`,
Pueue/Node sandbox tools, subagent launcher/runner, clipboard,
portal clients, and host MCP registrations.

Start at `default.nix` for the Home Manager module. Source layout:

- `sandbox.nix` assembles the wrapper and its PATH; the launcher and D-Bus clients live in `pineapplehunter/wrapper/`.
- `pi-update.nix` packages the resource updater. `mcp.nix` registers enabled MCP servers and supplies their bus names to the wrapper.
- `codex/` contains the host broker, auth command, image integration, and their packaging.
- `pineapplehunter/tools/subagents/` contains the subagent launcher and runner.
- The remaining service modules configure clipboard, Git signing, GitHub fetch, the Nix proxy, and Pi Remote tickets.

Extensions, global skills, external package declarations, and shared agent
instructions live in the separate
[pi-customizations](https://github.com/pineapplehunter/pi-customizations)
repository. Project-specific `.pi/skills` stay in this repository.

## Installing and updating customizations

After activating Home Manager/NixOS to install `pi-update`, populate the
managed checkout before launching Pi or subagents:

```sh
pi-update
# Or install from a local source checkout:
pi-update --local /absolute/path/to/pi-customizations
```

Plain `pi-update` shallow-clones the configured Git source. `--local` copies the
working tree, including uncommitted changes, without modifying the source or
copying its `node_modules`. `--repo URL`/`--branch NAME` (or
`PI_CUSTOMIZATIONS_REPO`/`PI_CUSTOMIZATIONS_BRANCH`) override the default
`pineapplehunter/pi-customizations` `main` source.

The updater installs runtime dependencies with `npm ci` before replacing
`~/.pi/agent/pi-update/checkout`. It does not install Pi peer dependencies
or run dependency scripts. Pi loads the checkout as a local package using
its `package.json`.

The launcher explicitly loads `extensions/pueue-tool/index.ts` and
`extensions/subagent-pueue/index.ts` from the managed checkout, including
with `--no-inherit-resources`. Run the updater before launching
subagents. Host code changes still need a rebuild; resources need only an update
and Pi reload/restart. Pi itself remains Nix-managed:
`pi-update` invokes the unwrapped executable's `update --extensions`, not
`pi update` (which would request a self-update).

The updater preserves unrelated preferences, authentication, sessions, and
MCP settings. It tracks the external package entries it adds and preserves
manual package choices, including version pins and resource filters. It
refreshes configured global external packages after activating the checkout.
A failed external update exits nonzero but may leave the new checkout active;
retry after fixing the error.
Home Manager activation itself performs no customization/package network update.

See [Upstream sources and update notes](UPSTREAM.md) for the patched packages,
their exact release pins, and what to check before upgrading. The resource
repository README covers portability, package ownership, and vendored skills.
The host MCP merge still uses `update-mcp.py` and remains independent of
customization updates.

## Host MCP defaults

Only `notifications` connects by default among host D-Bus MCP servers, with
direct tool exposure. Other installed host servers appear in `/mcp` but stay
disconnected until enabled. The sandbox-local `networking` server connects
by default with deferred exposure.
Their tools use deferred exposure: discover them through `tool_search` or
call them from codemode. Home Manager adds `+codemode` without replacing the
rest of your default tool selection.

To opt in for a trusted project, use **Enable in this project** in `/mcp`, or
add to its `.pi/mcp.json`:

```json
{
  "mcpServers": {
    "radicale-agent": { "enabled": true }
  }
}
```

Project overrides survive Home Manager switches. To set different home-wide
defaults for the managed servers, use `programs.pi-coding-agent.mcp.defaultServers`.
These settings control Pi's connections and tool exposure, not the sandbox's
D-Bus permissions.

## Private Pueue lifecycle

The wrapper directly executes Pi; it does not start Pueue or install a static
Pueue configuration/callback. The public Pueue extension automatically owns
a fresh private daemon, config, callback, and temporary directory per interactive
or RPC Pi process. Print/JSON mode starts no daemon. It never attaches to an
inherited config or host queue, and sets `PUEUE_CONFIG_PATH` and
`PI_PUEUE_NOTIFY_DIR` for subsequent commands. Reload/new/resume/fork within the
same process preserve that daemon; quitting kills tasks/daemon and removes its
temporary directory. The unrelated host Pueue user service is unchanged.

Children clear both inherited environment variables before Pi starts. Their
private adapter owns subagent completion/formatting and settlement shutdown;
the runner requires both `/pueue-notifications` and `/subagent-pueue-status`
before submitting the prompt and validates `pueue-subagent-exit` success/error.

## Common workspace

Every wrapped Pi session mounts the same per-user host directory,
`~/.local/share/pi-shared`, read/write at `/run/pi-shared`. This does not change
the project's working directory. The launcher starts an `AGENTS.md` index
when it first creates the directory; it never rewrites the index or restores
deleted files. Agents manage the index and all other files. The global
`AGENTS.md` points agents to the shared index.

Subagents inherit the live mount unless started with `--no-inherit-resources`.
Changes persist across launches on the same host; the directory is not synced
to other machines. Do not store credentials or files meant to stay private to
one project. Unwrapped Pi does not create the mount.

## Wrapper flags

Run `/wrapper` in Pi to print the host path backing `/tmp`.

By default, `pi` makes the nearest Git checkout writable inside the sandbox.
It walks up from the current directory to the first `.git` directory or file,
without looking for `flake.nix` or any other Nix project files. If a
`.git` file points outside the checkout, the wrapper also mounts the Git
metadata writable (including the shared metadata for linked worktrees).

Use `pi @cwd` to make only the current directory the project root, whether or
not it is in Git. Wrapper flags precede Pi arguments, for example:

```sh
pi @cwd --print "Summarize this directory"
```

Combine with `@debug-shell`, `@allow PATH` (read-only), or `@allow-rw PATH`.
`@@` ends wrapper flag parsing. `@dev` exposes the entire host `/dev` and mounts
`/sys` read-only for hardware discovery. Host device permissions still apply;
only enable it for trusted hardware/firmware work. Without it, the minimal
sandbox `/dev` remains unchanged.

### Multi-directory projects

Pass a TOML file to `@project` to start Pi in a synthetic `/project` directory.
Each top-level key names a bind mount. A plain path is writable; append `:ro`
to mount it read-only:

```toml
frontend = "../frontend"
backend = "/home/me/src/backend"
notes = "~/notes:ro"
```

```sh
pi @project ~/projects/my-app.toml
pi @project ~/projects/my-app.toml --continue
```

Pi sees `/project/frontend`, `/project/backend`, and `/project/notes`.
Relative paths are resolved from the TOML file's directory. Only the listed
directories are mounted under `/project`: the wrapper does not mount the
TOML file itself, its parent, or your working directory automatically. The file
is visible if it lives inside a listed directory. Mount sources need not be
Git checkouts; Git metadata outside a listed directory is not mounted
automatically. Mount names must be single path components; `.`, `..`, and
`.pi` are reserved. `@project` and `@cwd` cannot be combined.

Sessions are stored under `~/.pi/agent/project-sessions/<hash>`, where the hash
comes from the TOML file's resolved absolute path, not its contents. Reopening
the same file keeps its history even if you edit the mounts. Moving or renaming
the file selects a new history. Use `--continue` or `--resume` after the TOML
argument to open a saved session for that project.

## Document portal grants

On Linux, `pi-reset-document-grants.service` runs when the user systemd
manager starts after boot. It revokes all document portal permissions for
`io.github.pineapplehunter.Pi` only; the original files and other apps' grants
are untouched. A boot-ID stamp keeps new grants intact across logout/login in
the same boot. Home Manager and NixOS switches do not start the cleanup unit;
its first run after installation is on the next user manager startup. Check
its output with `journalctl --user -u pi-reset-document-grants.service`.

## Nix daemon access

Home Manager enables `pi-nix-daemon.socket` in the user manager's
`sockets.target`. The proxy listens at `$XDG_RUNTIME_DIR/pi-nix-daemon/socket`
and treats Pi clients as untrusted before forwarding requests to the host's
Nix daemon. Pi and its subagents see the proxy at the standard `/nix/var/nix/daemon-socket/socket`
path without changing their Nix configuration. They mount `/nix/store`
read-only and do not mount the host daemon socket or Nix state directory.

Pi and its subagents refuse to start if the proxy socket is missing. Start it
on the host with `systemctl --user start pi-nix-daemon.socket` if needed.
After activation, restart running Pi sessions. Inside Pi,
`nix store info --json` should report `"trusted": false`.

## Rootless networking

Each wrapped Pi launch gets a private network namespace. `slirp4netns`
provides outbound IPv4 without a privileged launcher or an HTTP proxy.
The wrapper needs unprivileged user namespaces and `/dev/net/tun`, and
fails closed if setup fails.

`--disable-host-loopback` blocks connections to the host's loopback services.
Host services listening on other addresses and LAN/VPN services may still be
reachable. Route changes do not stop Pi. IPv6 egress is not enabled.
Loopback still works inside the session, including between Pi and its
subagents. The helper disables its DNS proxy; Pi uses Quad9 and Cloudflare
directly.

Host services remain reachable through explicitly mounted sockets. For example,
Pi can use the filtered MCP bridge without reaching Zotero Desktop's localhost
listener. A host browser cannot see the namespace's loopback, so browser-based
logins that insist on a localhost callback may need to run on the host.
This does not revoke file portal grants.

### Host-local port previews

Ask Pi to publish a dev server port. The `networking` MCP server's `open`
tool returns a URL such as `http://127.77.12.34:5173`. The server inside Pi must
listen on `0.0.0.0` or its TAP address, not just `127.0.0.1`. Only TCP ports
1024–65535 are supported, with up to 16 open per instance. Run `/networking`
to see this Pi instance's current forwards without starting a model turn.
The MCP tools `status`, `close`, and `close_all` inspect or remove forwards.
Closing forwards does not stop the servers.

Each top-level wrapped Pi has its own host loopback address, so different
instances can publish the same port. Nothing is published at startup. The
wrapper only accepts requests for its own sandbox, keeps the slirp control
socket outside the sandbox, and closes all forwards when Pi exits. Previews
are not exposed to the LAN and cannot be opened from a subagent.

The browser review inbox uses the same broker automatically and gives you
its host-local URL. Its forward closes when the inbox closes, without
waiting for Pi to exit. Browser automation running inside Pi already shares
its network namespace and does not need a forward.

After switching, run `SHELL="$(command -v bash)" pi @debug-shell` in a project.
Check that `curl -4fsS https://example.com` works and that a known host service
bound only to loopback is unreachable via the slirp gateway (`10.0.2.2`).

## Sandbox `/etc` and TLS

The wrapper populates a private `/etc` with Bubblewrap `--file` copies, not host
`/etc` bind mounts:

- Generates minimal `passwd`, `group`, `nsswitch.conf` (`hosts: files dns`), and
  `host.conf`. Host systemd/mDNS NSS services are not available in the sandbox.
- Copies host `hosts` and `localtime`, plus files under `/etc/nix`; generates
  `resolv.conf` for the isolated network. Copies dereference NixOS's
  `/etc/static` symlinks without exposing that tree.
- Copies only `/etc/ssl/certs/ca-certificates.crt`, preserving host-added CAs,
  and creates the usual NixOS/Fedora bundle aliases. The other contents of
  `/etc/ssl` and `/etc/pki` are not exposed. `gai.conf` is omitted (glibc defaults).

These are launch-time snapshots: restart Pi after host trust, timezone, or
Nix configuration changes. Sandbox edits to these copies do not change the host.

The sandbox PATH includes `curl-upki`. The wrapper copies `/etc/upki/config.toml`
when present and mounts its configured `cache-dir` read-only (default
`/var/cache/upki`). Only the host `upki-fetch.service` updates the revocation
cache; sandboxed curl reads it. Subagents inherit the copied `/etc` and get the
same read-only cache mount. This does not enable UPKI in Node, Git, or every
other TLS client. UPKI soft-fails when no revocation data exists, so a successful
HTTPS request alone is not proof that revocation checking is active. Missing
UPKI configuration or cache is silently skipped. Populate the cache on the host with:

```sh
sudo systemctl start upki-fetch.service
```

## Host Codex chat

The Linux Pi wrapper enables the socket-activated broker and installs the
host-only `pi-codex-auth` command by default. Set
`programs.pi-coding-agent.codexHost.enable = false;` to opt out.
After applying Home Manager, run in a **host terminal**:

```sh
systemctl --user start pi-codex-host.socket
pi-codex-auth login work
pi-codex-auth status
pi-update --local /path/to/pi-customizations
```

Start a fresh `pi` and choose a model under **Codex (host)**
in `/model`. Run `pi-codex-auth` on the host to manage the account logins and
Auto reserve. Log in to Personal separately with `pi-codex-auth login personal`.
The reserve defaults to 15%.

Choose Personal, Work, or Auto in `/codex-route`. Enter changes just the
current session and is restored on resume. Ctrl+S also saves the highlighted
route as the default for sessions without an explicit choice. To set a
default model, use Ctrl+S separately in `/model`.

Auto is offered when both logins are configured. It uses Personal only
while its five-hour allowance is above the reserve, otherwise it tries
Work. If Work is unavailable it won't dip into the reserve. A Personal
quota error can switch to Work only before the response starts. The
providers refresh the host's public Codex catalog at startup and through
Pi's model refresh, so newly published
models are not limited to the catalog bundled with Pi. Offline startup uses
the broker's current catalog; a failed refresh retains it and reports a warning.
After rebuilding broker code, restart `pi-codex-host.service` on the host,
update customizations, and restart Pi. Stop or restart the socket only from
the host.

For chat failures, run `journalctl --user -u pi-codex-host.service --since '15 min ago'`
on the host. The `Codex chat failure` entry includes the account, upstream
HTTP status (if received), and whether streaming started, but not raw upstream
errors or credentials. For chat failures, Pi shows the provider's structured HTTP or stream error
code and display message, or its incomplete reason, when supplied. These details are not
written to the journal. A generic error means the broker had no display detail;
it does not by itself indicate a policy refusal.

Account credentials live under `~/.local/state/pi-codex-host/`, outside
the normal sandbox mounts. Do not expose that directory via a project mount,
portal, or wrapper allow flag. Only the broker's runtime socket directory
is mounted, read-only; the broker cannot execute tools or read the workspace.
Broker-enabled plain `pi` can run `codex-host/<model>` subagent presets,
including with `--no-inherit-resources`. Select one explicitly in `/subagents`;
the launcher does not rewrite presets or pass the parent's route to a new
child. See the [subagent guide](pineapplehunter/tools/subagents/SUBAGENTS.md).

Brokered `web_search` and `source_check` require the pinned `pi-web-access`
0.48.0 patch. See `extensions/codex-host/web/README.md` in pi-customizations
for activation and rollback. If `web_search` asks for `/login` or an OpenAI
API key while chat is using `codex-host`, run `pi list --no-approve`. The
plain `npm:pi-web-access` entry must be filtered with `"extensions": []`
in `~/.pi/agent/settings.json`, and the separate patched package path must
also be listed. Restore those entries and reload Pi rather than adding
credentials to the sandbox. `pi-update` preserves this manual override.

Hosted search follows `/codex-route` and does not fall back to paid OpenAI.
Independent search providers, page fetching, and the GitHub shim are unchanged.

`/usage` and the footer show the active host Codex account. In Auto, send a
prompt first so the broker can report which account it used. `/usage` can
check and redeem earned reset credits after a Pi confirmation; the host
binds the selection to the displayed account and credit and does not retry
redemption.

`/fast` checks whether the current model and account support priority
requests before enabling them. It starts off and turns off when you
change model, route, or session. Auto checks support again on whichever
account it selects, including Work on fallback; it won't silently send a
standard request instead. Priority can use more quota.

## Codex image generation

With `codexHost` enabled, the Linux wrapper ships the broker-only
`pi-codex-image-gen` tools. In a host terminal,
open `pi-codex-auth` and choose **Work images** or **Personal images** to manage
sign-ins. **Set image route** selects which sign-in to use, or turns routing off.
You can also use:

```sh
pi-codex-auth image-login work
pi-codex-auth images work       # work (default), personal, or off
pi-codex-auth status
```

Image logins are separate from chat and stored under
`~/.local/state/pi-codex-host/images/`. The selected image account is
independent of the chat model or route. If it is unconfigured or Off, Pi
does not fall back to another account or a local login. Image files are read
and saved in the sandbox; the host
receives only the request and reference bytes.

## Authenticated GitHub fetching

The Linux Pi wrapper enables the GitHub broker by default. Set
`programs.pi-coding-agent.githubFetch.enable = false;` to opt out. For
authenticated reads, sign in with `gh auth login --hostname github.com` on
the host.

After switching Home Manager, restart Pi. The service uses the host's normal
`gh` authentication; the sandbox receives no credentials. The sandbox's
`gh` shim supports the GitHub reads used by `pi-web-access`'s `fetch_content`:
repo metadata, trees,
README and file content, issue/PR details, and PR review comments. The
filtered D-Bus proxy exposes one method. The host service checks the complete
argument list and invokes a fixed `gh` executable without a shell. It does not
offer general `gh api`, search, auth, or write commands.

Public shallow clones still use sandbox-local Git. Private repos are fetched
via the read API, not cloned with the host login. Any repo the host login can
read through these operations is readable by the agent. Do not mount the
host's GitHub CLI config directory into the sandbox.

## Git identity, signing, and attribution

The Pi wrapper uses a filtered Git configuration generated from the host's
Home Manager `programs.git.settings.user` identity. It signs commits through
the automatically activated `pi-git-signing.service` on the host.
Only `GitSign1.SignCommit` is exposed through the filtered D-Bus proxy; the
sandbox receives no SSH key files or SSH-agent socket. Nothing from `~/.ssh`
is mounted by default. Git uses an opaque `pi-host-signer` key selector that the
client ignores; key selection stays entirely on the host.

The configured SSH public signing key (`programs.git.signing.key`, set to
`${config.home.homeDirectory}/.ssh/id_ed25519.pub`) is passed as an absolute path
to the host signer and must have its private half loaded in the host SSH agent.
The user service needs the host's `SSH_AUTH_SOCK` in its systemd environment.
`beast` defaults to the systemd-managed GnuPG SSH agent for user services.
If systemd isn't using the agent that holds your key, run on the host:

```sh
systemctl --user import-environment SSH_AUTH_SOCK
systemctl --user restart pi-git-signing.service
```

There are no Pi Git hooks or hook-path overrides. The agent must include
`Assisted-By: pi (<model>)` as the final nonempty message line itself. The repository's
`.pi/skills/commit-conventions/SKILL.md` describes this before-commit workflow.
Missing or malformed final attribution is rejected by the host signer with
the required format and instructions to correct the message and retry.
Repository hooks and custom `core.hooksPath` are untouched. The attribution is
the selected Pi model ID, not an independently verified upstream model behind
a router. Agents can read `PI_MODEL` to write the attribution, but neither the
signing client nor the host signer requires that environment variable.

The broker checks the final commit payload, requiring the host committer identity
and a final line matching `Assisted-By: pi \([^\s()]+\)` before automatically
signing in the SSH `git` namespace. Original authors are preserved for
cherry-picks/rebases. Missing or malformed attribution, unavailable keys, and
signing failures fail closed. Only payload bytes are sent over D-Bus; the signer
does not receive or verify a separate model name.
The broker does not execute repository hooks or accept commands, key paths, or
filenames from clients. Signature verification stays local with `ssh-keygen`.

This policy applies to broker-signed commits: writable Git repositories still
allow deliberately unsigned commits. Automatic signing grants the agent commit
signing authority under your identity, not proof of human review. Signed tags
and arbitrary SSH signing requests are not supported by this broker.

Rebuild Home Manager/NixOS and restart Pi to activate these changes; an already
running sandbox keeps its old configuration and D-Bus permissions.

## Pi Remote ticket broker (Linux)

Enroll each computer **on the host, outside Pi’s sandbox**. Choose an existing
Ed25519 identity from `ssh-add -L`, or load one with `ssh-add ~/.ssh/id_ed25519`.
Register its public key under a unique name at `/admin/hosts`. Run `pi-remote-setup`
on the host and enter that name and the agent WebSocket address. Press Enter to
accept the displayed defaults. Alternatively, set
`~/.config/pi-remote/host.json` to:

```json
{"host_name":"build-laptop"}
```

The default origin is `https://pi-agent.s.ihavenojob.work`. To use another
gateway add an `origin` field. Verify that systemd can see the enrolled key
on the host:

```sh
systemd-run --user --quiet --pipe --wait --collect -- ssh-add -l -E sha256
```

On hosts where systemd does not see the right agent, run
`systemctl --user import-environment SSH_AUTH_SOCK` from the shell that sees
it and restart `pi-remote-ticket.service` after a socket change.
The broker matches the gateway's enrolled fingerprint against local identities
and uses SSHSIG without opening any host private key file.

The private origin must serve `/agent/challenge`, `/agent/ticket` and
`/agent/ws` with a certificate trusted by the host and the sandbox. The extension discovers `wss://agents.example.org/agent/ws` from this origin via `pi-remote-request-ticket --ws-url`.
After installing the updated Home Manager module, start **new** Pi wrappers
and workers: D-Bus filters are created at launch. An unenrolled host can still
use ordinary Pi.

`pi-remote-request-ticket` is an internal helper on Pi's PATH, not the host's
login PATH. Inside the wrapper it takes just one canonical
`ssh-ed25519 BASE64` agent public key on stdin (optional final LF). Its stdout
is a short-lived secret; pipe it only to the requesting agent, never log it.
A dedicated worker bus allows only `PiRemoteTicket1.RequestTicket` and `PiRemoteTicket1.GetWebSocketURL`; parent
bus integrations are unchanged. The host signer constructs the namespaced
message itself. No sandbox can select a URL, key path, namespace or message,
and neither the host key nor an SSH agent socket is forwarded. The extension
proves ownership of its own ephemeral key before opening a Pi session.

For troubleshooting, check that `pi-remote-request-ticket` and `ssh-keygen`
are on the sandbox PATH and `pi-remote-ticket.service` is D-Bus activatable
on the host. Verify the origin, TLS trust and enrollment name and loaded key; never send
tickets or private keys with diagnostics. Disable the host in `/admin/hosts`
to revoke it; to rotate, disable the old enrollment and enroll the new public key under the same name.

### Unlock the SSH key on `beast`

The lingering user manager starts the GnuPG SSH socket at boot. A forwarded or
shell-started agent does not supply keys to this agent.

Import the enrolled key **once**, from an interactive host terminal. Use its
private key path if it differs from the example:

```sh
GPG_TTY="$(tty)" gpg-connect-agent updatestartuptty /bye
SSH_AUTH_SOCK="$XDG_RUNTIME_DIR/gnupg/S.gpg-agent.ssh" ssh-add "$HOME/.ssh/id_ed25519"
```

Choose a passphrase for GnuPG's imported copy and check that `ssh-add` reports
`Identity added`. This does not change the original key or its enrollment.

GnuPG keeps the imported key across reboots, but not its cached passphrase.
After a reboot, or when the passphrase cache expires, log in and run:

```sh
pi-remote-setup unlock
```

Enter the passphrase you chose for GnuPG. The command sets GnuPG's terminal
and tests signing with `~/.ssh/id_ed25519.pub` by default. Pass a different
public key path as `pi-remote-setup unlock /path/to/key.pub` if needed. If Pi
Remote and Pi's Git signer use the same key, this unlocks both. No separate
`ssh-agent` or broker restart is needed.

## Checks

```sh
python3 -m unittest discover -s home/pi-coding-agent/tests -p 'test_update*.py'
nix flake check --no-build --all-systems
```

Wrapper D-Bus tests need `dbus-next` and an explicitly private `dbus-run-session`;
see `tests/test_wrapper_dbus.py` and `tests/test_git_signing.py`. Signing tests
also need Git and OpenSSH; they create a temporary private SSH agent and never
use host keys or the desktop bus. They cover a signed commit and rejection of
an invalid message. For example, in a
Python environment with `dbus-next` installed:

```sh
PI_WRAPPER_TEST_PRIVATE_BUS=1 dbus-run-session -- \
  python3 -m unittest discover -s home/pi-coding-agent/tests -p 'test_git_signing.py'
PI_WRAPPER_TEST_PRIVATE_BUS=1 dbus-run-session -- \
  python3 -m unittest discover -s home/pi-coding-agent/tests -p 'test_pi_remote_ticket.py'
```

Resource tests moved to pi-customizations.
