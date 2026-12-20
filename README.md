# UpRoot

**An AI-powered privilege-escalation copilot for security labs.**

Version: `0.1.0` · Development

Made by **Aryan Giri** · [GitHub](https://github.com/giriaryan694-a11y)

---

## Disclaimer

UpRoot is intended for educational use and authorized security research.

- Only use it on systems you own or in environments where you have explicit permission to test, such as TryHackMe, Hack The Box, or your own virtual machines.
- Unauthorized access to computer systems may be illegal. You are responsible for ensuring that your use of this tool is authorized.
- The software is provided "as is", without any warranty. The author is not responsible for misuse, damage, data loss, or legal consequences.
- You are responsible for following applicable laws, platform rules, and the scope of any security assessment.

Use it only in environments where you are authorized to work.

---

## What is UpRoot?

UpRoot connects an existing shell session to an AI agent through an OpenAI-compatible API. It supports TCP reverse-shell listeners, SSH connections, and HTTP(S) webshell endpoints.

Once connected, the agent can inspect the target environment, organize its findings, and help investigate possible privilege-escalation paths. You can monitor its activity, provide instructions while it is running, pause it, or take over manually.

UpRoot is not a one-click route to root access. It is a research copilot, and its results depend heavily on the model being used and the environment being tested.

All commands and their output are recorded in the session logs, making it easier to review what happened during a session.

## Features

- **Multiple connection methods:** Supports TCP reverse-shell listeners, SSH authentication with passwords or keys, and HTTP(S) webshell endpoints. Webshell requests support command placeholders or configurable command parameters.
- **Interactive terminal interface:** Includes status bars, a framed prompt, a color-coded transcript, expandable thinking sections, mouse-wheel scrolling, arrow-key navigation, and Page Up/Page Down support.
- **Live interaction:** The agent runs in a worker thread, so you can send instructions while it is working. Use `Esc Esc` or `/stop` to interrupt the current task.
- **Flexible model support:** Includes provider presets for NVIDIA, OpenAI, OpenRouter, Groq, Ollama, LM Studio, llama.cpp, vLLM, and custom endpoints. Models can be fetched and searched from the picker. Local inference is supported.
- **Tool-calling compatibility:** Uses native tool calling when available, with an automatic JSON-protocol fallback for compatible models that need it.
- **Permission controls:** Supports `autonomous` and `safe` modes. Autonomous mode allows commands to run without individual approval. Safe mode asks for approval when commands match configured dangerous patterns.
- **Research tools:** Includes `web_search` and `read_url` for security research. Search prioritizes sources such as NVD, CVE.org, GTFOBins, Exploit-DB, and MITRE. URL reading is restricted to trusted domains. Retrieved content is treated as untrusted data and cannot change execution permissions or override session rules.
- **Privilege-escalation playbooks:** Includes research guidance for common Linux and Windows privilege-escalation areas. Kernel privilege-escalation techniques are covered as research guidance only.
- **Session management:** Saves transcripts, findings, session data, and a command audit log. You can resume previous sessions, start a new one, or delete an existing session.

## Tested on

- **Attacker machine:** Linux, including Kali Linux and Kali on WSL.
- **Target environment:** TryHackMe's [Linux PrivEsc room](https://tryhackme.com/room/linprivesc).

Windows enumeration and playbooks are present in the codebase, but they have not yet been validated against a live Windows target.

## 🎥 Video Demonstration

The following recordings demonstrate Uproot's workflow, from establishing an SSH connection to obtaining and verifying root access in the demonstration environment.

### 1. SSH Connection & Enumeration

The agent connects to the target machine over SSH and begins its enumeration process.

[▶ Watch: SSH Connection & Enumeration](https://github.com/user-attachments/assets/0cba8d49-e438-44db-ab26-3eb8f299f7d5)

### 2. Privilege Escalation Through Cron Jobs

The agent identifies and uses a cron-job misconfiguration to obtain root privileges.

[▶ Watch: Cron-Based Privilege Escalation](https://github.com/user-attachments/assets/a27664ab-106a-49af-b64f-c96821d96c9d)

### 3. Reverse Shell & Root Verification

Following instructions, the agent initiates a reverse-shell connection. The shell connection is intercepted, and the `whoami` command is executed to verify the session's privileges. The output confirms that the session is running as `root`.

[▶ Watch: Reverse Shell & Root Verification](https://github.com/user-attachments/assets/e27bc77b-d015-4f82-98c4-bc952401b2a4)

### Recording & Compression Notice

**Transparency note:** These are edited demonstration recordings. I trimmed unnecessary portions and reduced video quality through compression to keep the clips lightweight and suitable for the GitHub README.

Consequently, the uploaded recordings may not represent the original video quality or full execution timeline. The original recordings are not modified by these published compressed versions.

## Requirements

- Python **3.9 or newer**.
- Linux is recommended for the attacker machine.
- A terminal with mouse support for mouse-wheel scrolling. Arrow keys and Page Up/Page Down are also available.

## Installation

Clone the repository and install the dependencies:

```bash
git clone https://github.com/giriaryan694-a11y/uproot.git
cd uproot

python3 -m venv venv
source venv/bin/activate

pip install -r requirements.txt
pip install -e .
```

For cloud-based model providers, configure the appropriate API key. Local inference does not require a cloud API key.

```bash
export NVIDIA_API_KEY=your-api-key
```

You can also use the corresponding environment variable for OpenAI, OpenRouter, or Groq.

### Running UpRoot

```bash
uproot
```

On the first run, you will be guided through model selection and session setup.

Other available commands:

```bash
uproot setup       # Configure or update model profiles
uproot resume      # Resume a saved session
uproot --version   # Display the installed version
```

## Quickstart

### 1. Configure a model

Choose a provider from the model picker. You can fetch available models with `Ctrl-F`, search the results, and select the one you want. You can also enter a model ID manually.

For local inference, configure a supported local provider such as Ollama, LM Studio, llama.cpp, or vLLM.

Environment-variable references can be used for API keys so that the actual key does not need to be stored in the configuration file.

### 2. Start a session

Choose one of the supported connection methods:

- **TCP listener:** Configure the listener for an authorized lab connection.
- **SSH:** Enter the host, port, and username, then authenticate using a password or SSH key.
- **Webshell:** Provide the endpoint and configure its command placeholder or parameter.

Only connect to systems and endpoints that you are explicitly authorized to test.

### 3. Work with the agent

Once the session is active, you can let the agent begin its enumeration workflow or give it a specific objective.

You can also send instructions while it is working. Use `Esc Esc` or `/stop` to interrupt the current task.

The `/enum` command starts the enumeration workflow.

## In-session commands

| Input | Description |
|---|---|
| `/` | Display the available commands |
| Plain text | Chat with the agent or provide instructions |
| `Esc Esc` / `/stop` | Stop the current task |
| `!cmd` | Run a command on the target while the agent is idle |
| `/permissions autonomous\|safe` | Switch permission modes |
| `/model` | Open the model picker |
| `/model <id>` | Switch to a specific model |
| `/models` | List configured model profiles |
| `/new` | Start a new session |
| `/delete` | Delete the current session and its history |
| `/exit` | Save and exit |
| `/auto` | Allow the agent to execute its tools |
| `/manual` | Switch to advice-only mode |
| `/thinking on\|off` | Show or hide available thinking output |
| `/shell` | Open the raw target shell |
| `/enum` | Start the enumeration workflow |
| `/task <text>` | Set a task or objective |
| `/findings` | Review recorded findings |
| `/info` | Display session information |
| `/save` | Save session data |
| `/reconnect` | Reconnect to the target |
| `/clear` | Clear the terminal transcript |

For raw-shell sessions, `Ctrl+]` detaches from the shell. Webshell connections use line-based interaction.

**Navigation:** Use the mouse wheel, arrow keys, or Page Up/Page Down to scroll. Click a `-- thinking --` section to expand or collapse it.

## Configuration and stored data

UpRoot stores its configuration and session data locally.

| Item | Location or behaviour |
|---|---|
| Configuration | `~/.uproot/config.json` |
| Custom data directory | Set using `UPROOT_HOME` |
| Configuration permissions | Created with restrictive file permissions (`600`) |
| API keys | Environment-variable references are recommended |
| SSH passwords and passphrases | Never saved; requested again when resuming |
| Webshell URLs | Stored as provided in the session configuration |
| Session data | `~/.uproot/sessions/<id>/` |

**A note about credentials:** API keys entered directly into the configuration are stored in plaintext. Using environment-variable references is recommended instead.

Webshell URLs are saved as-is, so query parameters containing credentials or other secrets may also be stored. Avoid including sensitive values in URLs whenever possible.

Each session contains its transcript, findings, a `loot/` directory, and a `commands.log` audit trail. Command output is recorded with a SHA-256 hash.

The agent's file-upload functionality can only access files inside the session's loot directory. It does not have a host-shell tool. Commands issued through the session are intended for the target system, not the attacker's machine.

## Tests

Run the available verification script:

```bash
python verify_tab.py
```

The headless regression suite covers:

- Model-picker navigation and validation.
- Webshell transport handling, including templates, parameters, encoding, and agent integration.
- Slash-command handling.
- Permission checks and command approval.
- Research-source protections.
- NFS playbook behaviour.
- Terminal chat, confirmation, and scrolling.

## Known limitations

UpRoot is still in early development. There are a few things worth knowing before using it:

- **Development status:** Version `0.1.0` is not considered production-ready. Expect bugs and unfinished features.
- **Model quality:** Results depend on the selected model. Smaller or locally hosted models may be less reliable at privilege-escalation reasoning. They may also use the slower JSON tool-calling fallback.
- **Thinking output:** Thinking sections are only displayed when the model endpoint streams reasoning deltas.
- **No guaranteed results:** UpRoot can miss findings or reach incorrect conclusions. Always review the collected evidence yourself. Findings such as `id` and `whoami` output should be checked independently.
- **Web search:** `web_search` uses DuckDuckGo's HTML endpoint rather than a dedicated search API. Requests may be rate-limited or blocked.
- **URL access:** `read_url` is limited to the configured trusted-domain allowlist. It does not support arbitrary websites.
- **Webshell transport:** Webshell communication uses GET requests. It does not provide exit codes, and interactive behaviour is limited to line-based input.
- **TCP listener:** The listener uses marker-based output framing rather than a real PTY. Interactive terminal programs such as `vi`, `less`, and `passwd` are not supported. Timeouts may require the connection to resynchronize.
- **No bundled exploits:** UpRoot does not include exploit binaries or automated kernel exploits. Kernel privilege-escalation coverage is research guidance only.
- **Permission settings:** Autonomous mode is the default and can execute commands without individual confirmation. This is intended for disposable lab targets. Use safe mode when approval checks are needed.
- **Windows support:** Windows enumeration and playbooks are present but remain untested against a live Windows environment.

## Ethics and intended use

UpRoot was built to make security-lab research easier to explore, document, and review.

It is intended for controlled environments such as personal virtual machines, CTFs, and explicitly authorized assessments. The operator remains responsible for the target, the scope, and every action performed during a session.

Do not use UpRoot to access systems without permission.

---

**Made by Aryan Giri**  
[GitHub: giriaryan694-a11y](https://github.com/giriaryan694-a11y)
