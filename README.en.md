# Mesa

[![Tests](https://github.com/dantasraphael45-glitch/mesa-hub-ias/actions/workflows/tests.yml/badge.svg)](https://github.com/dantasraphael45-glitch/mesa-hub-ias/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[Leia em português](README.md)

A panel on your own computer for using **Claude** and **Codex** from a single screen: ask one, both, or a small team of agents, and keep everything in a history.

> **The interface is in Portuguese.** Button and menu names below are written exactly as they appear on screen.

Mesa is an independent project. It is not an Anthropic or OpenAI product, and neither company endorses it.

![Mesa home screen with the task column, the response area and the history (sample data)](docs/img/mesa-inicio.png)

> The responses shown in the images on this page are samples.

> [!WARNING]
> **Mesa lets the AIs act on your computer.** For work requests, Claude runs **without asking permission** to read, change or delete files and to run commands. Read [Privacy and security](#privacy-and-security) before using it.

## What it does

- **Uma IA** (one AI): sends the request to Claude or Codex, or picks one itself in **Automático** mode.
- **Juntas** (together): the same request to both, with both answers on screen together.
- **Depois** (then): one continues the other's work.
- **Conversa** (conversation): the two discuss and deliver a final version.
- **Agentes** and **Orquestrar** (agents and orchestrate): a team with roles (scriptwriter, reviewer, image designer, programmer, or your own) splits a goal into steps.
- **Continue:** resumes a conversation where it stopped, including conversations you already had in Claude Code and Codex.
- **Fallback:** if one AI hits its usage limit, another takes over.
- **Attachments, searchable history, gallery, usage, request templates and backup.**

![Two answers, from Claude and Codex, to the same request (sample answers)](docs/img/mesa-juntas.png)

![Mesa agents and orchestration panel (sample data)](docs/img/mesa-agentes.png)

## Requirements

1. **Windows.**
2. **Python 3.10 or newer** ([python.org](https://www.python.org/downloads/windows/)). Mesa uses only the standard library: there are no packages to install.
3. At least one of these, installed and signed in to your account:
   - the **Claude** command line (`claude`, from Claude Code);
   - **Codex** (app or command line).

AI usage counts against your subscription or credits, the same as using each tool directly.

## Installation

**1. Download the project**, either way:

- With Git:

  ```powershell
  git clone https://github.com/dantasraphael45-glitch/mesa-hub-ias.git
  cd mesa-hub-ias
  ```

- Without Git: on [GitHub](https://github.com/dantasraphael45-glitch/mesa-hub-ias), click **Code** → **Download ZIP**, extract it and open the extracted folder.

**2. Open PowerShell in that folder** (in File Explorer, click the address bar, type `powershell` and press Enter).

**3. Run:**

```powershell
py -3 abrir.py
```

The window opens in Edge or Chrome (or your default browser) at `http://127.0.0.1:8787`.

## First use

1. Under **Estado** (status), check that Claude and Codex show as available.
2. Type your request in **Pedido**. Start with something harmless, such as "Write 5 short hooks for a video about coffee".
3. Keep **Uma IA** and **Automático**, or pick another mode.
4. Press **Enviar** (send), or Ctrl+Enter.
5. To go on in the same conversation, use **Continuar esta conversa** below the answer.

By default the AIs answer in Portuguese unless you ask for another language. They work in the `aplicativo` folder inside your Windows profile. To use a different one, copy `.env.example` to `.env`, add the line below (with your folder) and restart Mesa:

```text
MESA_PASTA=D:\my-projects
```

This folder does **not** stop Claude from reaching the rest of the computer. To restart, closing the window is not enough, because the server keeps running: end the `pythonw` process in Task Manager (or reboot) and open it again.

Optional keys (Anthropic API, Grok) and other settings are in the [technical reference](docs/referencia.md) (in Portuguese).

## Privacy and security

**What the AIs can do on your computer**

| AI | In work requests |
|---|---|
| **Claude** (command line) | Runs with `--dangerously-skip-permissions`: it **does not ask for confirmation**. It can read, change and delete whatever your Windows user can, run commands, and use the plugins and connectors you have configured |
| **Codex** | Runs in Codex's own `workspace-write` sandbox: writing is confined to the working folder (plus the generated-images folder for image requests). Reading is **not** restricted by Mesa |

Recommended precautions:

- Do not open files, pages or repositories you do not trust: malicious text may try to give the AI orders.
- Keep a copy of anything important.
- The **PC** tab runs PowerShell commands with your permissions.

**Where your data goes**

- History, attachments and backups stay on your computer, inside the project folder, **unencrypted**.
- Requests, attachments and whatever the AI reads to answer are sent to the service of the AI in use (Anthropic, OpenAI and, if you set up Grok, Cursor or xAI).
- The **summary** of a job is written by Claude, even when Codex did the work.
- **Fallback is on by default:** at a usage limit, the work moves to another service. To turn it off, create `data/config.json` containing `{"auto_reserva": false}`.

**Access to the screen**

Mesa listens only on `127.0.0.1` and requires a token, which protects against websites open in your browser. It does **not** protect against other programs or other users on the same computer, who can open the local address. Do not use it on a shared computer and do not expose the port to the network.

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
