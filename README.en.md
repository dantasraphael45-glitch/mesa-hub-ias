# Mesa

[![Tests](https://github.com/dantasraphael45-glitch/mesa-hub-ias/actions/workflows/tests.yml/badge.svg)](https://github.com/dantasraphael45-glitch/mesa-hub-ias/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[Leia em português](README.md)

A panel on your own computer for using **Claude** and **Codex** from a single screen: ask one, both, or a small team of agents, and keep everything in a history.

> **The interface is in Portuguese.** Button and menu names below are written exactly as they appear on screen.

Mesa is an independent project. It is not an Anthropic or OpenAI product, and neither company endorses it.

![Mesa home screen with the history on the left, the request box in the center and ready-made recipes (sample data)](docs/img/mesa-inicio.png)

> The responses shown in the images on this page are samples.

> [!WARNING]
> **Check Mais → Permissão e reserva before sending requests.** New installations start with restricted Claude access and fallback disabled. Upgrades with existing history may retain unrestricted access, including commands without confirmation.

## What it does

- **Uma IA** (one AI): sends the request to Claude or Codex, or picks one itself in **Automático** mode.
- **Juntas** (together): the same request to both, with both answers on screen together.
- **Depois** (then): one continues the other's work.
- **Conversa** (conversation): the two discuss and deliver a final version.
- **Agentes** and **Orquestrar** (agents and orchestrate): a team with roles (scriptwriter, reviewer, image designer, programmer, or your own) splits a goal into steps.
- **Continue:** resumes a conversation where it stopped, including conversations you already had in Claude Code and Codex.
- **Projects** group conversations, context and working folders. Save replies as TXT, Markdown or Word files.
- **Fila** lets you schedule, edit, reorder and pause Claude and Codex requests. The Cursor queue is separate under **Mais**.
- **Optional fallback** lets another AI take over when the first one reaches a usage limit.
- **Attachments, searchable history, gallery, usage, request templates and backup.**

![Two answers, from Claude and Codex, to the same request (sample answers)](docs/img/mesa-juntas.png)

![A team of agents working step by step (sample data)](docs/img/mesa-agentes.png)

![The same screen in the dark theme (sample answers)](docs/img/mesa-escuro.png)

## Requirements

1. **Windows.**
2. **Python 3.10 or newer** ([python.org](https://www.python.org/downloads/windows/)). Mesa uses only the standard library: there are no packages to install.
3. At least one of these, installed and signed in to your account:
   - the **Claude** command line (`claude`, from Claude Code);
   - **Codex** (app or command line).

AI usage counts against your subscription or credits, the same as using each tool directly.

## Installation

1. **[Download the .zip](https://github.com/dantasraphael45-glitch/mesa-hub-ias/archive/refs/heads/main.zip)** and extract it (right-click → **Extract All**).
2. In the extracted folder, double-click **Instalar Mesa** ("Install Mesa").

Mesa opens and leaves a shortcut on your desktop. If Python is missing, the installer opens the official page. Windows may warn you because the file came from the internet; you can read it here: [`Instalar Mesa.cmd`](Instalar%20Mesa.cmd).

<details>
<summary>Prefer the terminal?</summary>

```powershell
git clone https://github.com/dantasraphael45-glitch/mesa-hub-ias.git
cd mesa-hub-ias
py -3 abrir.py
```

Use `py -3 abrir.py --atalho` to create the shortcut too.

</details>

The window opens in Edge or Chrome (or your default browser) at `http://127.0.0.1:8787`.

## First use

1. Check provider availability above the message box. Under **Mais**, choose a theme and review **Permissão e reserva**.
2. Type your request in **Pedido**. Start with something harmless, such as "Write 5 short hooks for a video about coffee".
3. Click **Automático** to choose who replies or let Mesa decide.
4. Press **Enviar** (send), or Ctrl+Enter.
5. Send the next message in the same conversation to continue.

By default the AIs answer in Portuguese unless you ask for another language. They work in the `aplicativo` folder inside your Windows profile. To use a different one, copy `.env.example` to `.env`, add the line below (with your folder) and restart Mesa:

```text
MESA_PASTA=D:\my-projects
```

In unrestricted mode the working folder does not limit Claude. To restart, stop the server process and run the launcher again. Closing the window leaves the server running.

Optional keys (Anthropic API, Grok) and other settings are in the [technical reference](docs/referencia.md) (in Portuguese).

## Privacy and security

**What the AIs can do on your computer**

| AI | In work requests |
|---|---|
| **Claude** (command line) | **Segura** allows reading and editing in the working folder, without commands, plugins or connectors. **Livre** grants the privileges of your Windows account, including deleting files and running commands without confirmation |
| **Codex** | Runs in Codex's own `workspace-write` sandbox: writing is confined to the working folder (plus the generated-images folder for image requests). Reading is **not** restricted by Mesa |

Recommended precautions:

- Do not open files, pages or repositories you do not trust: malicious text may try to give the AI orders.
- Keep a copy of anything important.
- The **PC** tab runs PowerShell commands with your permissions.

**Where your data goes**

- History, attachments and backups stay on your computer, inside the project folder, **unencrypted**.
- Requests, attachments and whatever the AI reads to answer are sent to the service of the AI in use (Anthropic, OpenAI and, if you set up Grok, Cursor or xAI).
- The **summary** of a job is written by Claude, even when Codex did the work.
- If **fallback** is enabled, another service may receive your request and partial work. Review project memory too, as it is sent as context.

**Access to the screen**

Mesa listens on `127.0.0.1`. Use `py -3 abrir.py` to open it, including after a server restart. The launcher authorizes the window with a single-use ticket. Typing the address in a new browser does not grant access. Programs running under your Windows account can also obtain access. Keep the port off the network.

To report a security issue, see [SECURITY.md](SECURITY.md).

## Limitations

- Built for Windows only.
- The interface is in Portuguese.
- It depends on Anthropic's and OpenAI's programs: an update to them may break a feature.
- Cursor is not called automatically: the request goes to a queue the Cursor agent has to read.
- Through the Anthropic API (with `ANTHROPIC_API_KEY`), Claude only returns text, with no tools.
- The cost shown under **Uso** is what Claude reports; Codex does not report cost.

## Testing

```powershell
py -3 -I -m unittest discover -s tests -v
```

The tests do not call the AIs.

## Contributing

Suggestions and fixes are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Technical details are in [docs/referencia.md](docs/referencia.md) and version changes in [CHANGELOG.md](CHANGELOG.md), both in Portuguese.

## License

[MIT](LICENSE)
