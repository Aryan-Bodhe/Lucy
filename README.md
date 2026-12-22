# Lucy

A terminal-native AI coding copilot focused on fast, transparent, and low-friction software development.

Lucy combines an LLM with local tools, live progress updates, and explicit user approvals to provide an interactive coding experience directly from your terminal.

> **Status:** v1.0.0 (Initial Release)

---

## Features

- 🤖 GPT-5.4-mini powered coding assistant
- 🛠️ Secure local tool execution
- 🔒 Explicit approval for sensitive operations
- 📦 Modular Agent Skills architecture
- ⚡ Live tool execution progress
- 📝 Persistent command history
- 🔑 API key login (`lucy login`): hidden input, checked with OpenAI before it's saved, stored in your OS keyring
- 🖥️ Cross-platform support (Linux, macOS, Windows)

---

## Installation

### Option 1 — Install directly from GitHub

```bash
pipx install git+https://github.com/aryan-bodhe/lucy.git
```

### Option 2 — Clone the repository

```bash
git clone https://github.com/aryan-bodhe/lucy.git
cd lucy
pip install .
```

---

## Setup

Authenticate with your OpenAI API key:

```bash
lucy login
```

Paste the key and press Enter. The paste stays hidden; Lucy confirms it with the
key's last four characters (`Got sk-…a1b2`), checks it with OpenAI (a lookup of
the model, which spends no tokens), and saves it to your OS keyring only once
OpenAI accepts it. A rejected key asks you to paste again.

You can create an API key here:

https://platform.openai.com/api-keys

---

## Usage

Start an interactive session:

```bash
lucy
```

Logout and remove your stored credentials:

```bash
lucy logout
```

Show available commands:

```bash
lucy --help
```

Display version:

```bash
lucy --version
```

---

## Requirements

- Python 3.12+
- OpenAI API Key

---

## Security

Lucy never executes sensitive operations without asking for confirmation.

Your API key is stored using your operating system's secure credential storage (Keychain, Credential Manager, Secret Service/KWallet) when available.

---

## Roadmap

- Parallel tool execution improvements
- Better interruption support
- Installation diagnostics (`lucy doctor`)
- Additional model providers
- Additional Agent Skills

---

## Contributing

Issues and pull requests are welcome.

For development:

```bash
git clone https://github.com/aryan-bodhe/lucy.git
cd lucy
pip install -e ".[dev]"
```

### Tracing with LangSmith (optional)

Lucy can send a trace of each session (model calls, tool calls, token usage)
to [LangSmith](https://smith.langchain.com). Each Lucy session appears as one
conversation in LangSmith's **Threads** view. Tracing is off by default and
needs the `tracing` extra (`pip install "lucy-code[tracing]"`, already part of
`dev`).

```bash
lucy tracing on                     # asks for a LangSmith API key, verifies it, stores it
lucy tracing on --project my-proj   # change the project (default: Lucy)
lucy tracing on --endpoint https://eu.api.smith.langchain.com   # EU region
lucy tracing status                 # show settings (also plain `lucy tracing`)
lucy tracing off                    # stop tracing; the key stays stored
lucy tracing off --forget-key       # stop and remove the key
```

The API key is stored in your OS keyring, like the OpenAI key; the other
settings live in Lucy's config file (`~/.config/Lucy/config.toml` on Linux),
which `lucy tracing status` shows. Set `LUCY_TRACING=0` (or `1`) to force
tracing off (or on) for a single run. Lucy ignores `LANGSMITH_*` environment
variables and `.env` files, so credentials exported for other projects never
redirect its traces. `lucy doctor` verifies the key with LangSmith.

When a session is traced, Lucy says so under the banner. Traces include your
prompts, file contents read by tools, and command output.

---

## License

MIT