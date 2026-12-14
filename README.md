# Jass v2.5

A personal voice/text assistant project (Windows-focused) that combines:
- an LLM brain (via OpenAI-compatible APIs),
- on-screen vision (screenshots + vision model),
- system and browser control (apps, window focus, keyboard/mouse, Brave/Chrome via CDP),
- speech output (TTS) and speech input (microphone),
- persistent memory and optional integrations (web search, reminders, notes workflows).

> **Note:** This repository snapshot is provided as-is. Some features depend on local tools, browser profiles, and third-party services (API keys, network access).

## AI-assisted development

- Approximately **95% of the code in this repository was generated with AI assistance** (human-guided).
- **Model used:** **Big Pickle** (provider: **opencode**, model ID: `big-pickle`).
- **How it was made:** the codebase was produced through iterative, conversational development sessions—describing goals and constraints, requesting implementations/refactors, reviewing diffs, and applying changes step by step (including module scaffolding, feature wiring, documentation edits, and cleanup). Human input directed design choices, tested behavior in the local environment, and decided what to keep or modify.
- Also, this is my **first official project**, so I'd really appreciate any advice you could give me.

## Highlights

- **Conversation loop**: voice + keyboard input, text/voice output (`jass.py`)
- **Tools architecture**: the model selects tools from a defined catalog; execution is handled by the app
- **Screen awareness**: capture and analyze the screen; assist with clicking/focusing targets when configured
- **Background helpers** (modules in the codebase, under `Tools/`): reminders/agenda announcer, supervisor runner, and an autonomous “thinker” loop (behavior depends on your local setup)

## Requirements

- **OS**: Windows (most automation features are Windows-oriented)
- **Python**: 3.10+ recommended
- **Microphone & speakers** (optional, for voice mode)
- API keys for your chosen LLM/TTS providers (see Configuration)

## Quick start

1. **Clone** the repository and open a terminal in the project folder.
2. **Create and activate** a virtual environment (example):

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. **Install dependencies**:

   ```powershell
   pip install -U pip
   pip install -r requirements.txt
   ```

4. **Configure environment variables** (see below), then run:

   ```powershell
   python jass.py            # voice + keyboard (if microphone available)
   python jass.py --texto    # keyboard only
   ```

Type `salir` or `exit` to shut down (by voice, the configured shutdown phrase is typically "apágate" in Spanish).

## Configuration

Create a `.env` file in the project root (do **not** commit it). Use the following as a starting point and adjust to your providers:

```env
# Brain (LLM): provide ONE provider key (or both, Gemini wins by default).
GEMINI_API_KEY=your_key_here
# OPENROUTER_API_KEY=your_key_here

# Optional LLM overrides (base URL and model otherwise follow the active key,
# so an OpenRouter key is never sent to the Gemini endpoint).
# LLM_PROVIDER=gemini|openrouter|custom
# LLM_BASE_URL=https://openrouter.ai/api/v1
# LLM_MODELO=google/gemma-3-27b-it:free
# LLM_TEMPERATURA=0.3
# TIEMPO_MAX_LLM=60

# Optional: TTS (DashScope / Qwen TTS)
# DASHSCOPE_API_KEY=your_key_here

# Optional: your Obsidian vault (defaults to ~/Documents/AI, then OneDrive).
# JASS_VAULT_DIR=C:\path\to\your\vault
```

Common settings live in `config.py` (models, paths, timeouts, voice/language options). Paths are resolved from the current user's home folder, never hard-coded; `config.asegurar_directorios()` creates the working folders at startup and reports any failure instead of crashing.

## Project structure (high level)

| Area | Typical files/modules |
|------|------------------------|
| Entry point | `jass.py` |
| Brain / LLM | `brn.py` (and related config) |
| I/O | `ears.py`, `eyes.py`, `voice.py` |
| Tools & actions | `tools.py` (catalog), `hnds.py`, `funct.py`, `cdp.py` |
| Memory & state | `mem.py`, `memoria.json` (runtime) |
| Helpers (in `Tools/`) | `rmnd.py`, `superv.py`, `thinker.py`, `archivos.py` (vault notes & file search) |

Exact filenames may evolve; use this as a map, not a contract. Helper modules live inside the `Tools/` package and are imported as `from Tools import ...`.

## Safety & privacy

- **Never commit API keys** or personal `.env` files.
- Screen capture, keyboard/mouse automation, and browser control can affect your system. Use in a controlled environment and review permissions.
- Logs and temporary audio may be written under the project directory depending on configuration.

## Troubleshooting (quick tips)

- If microphone input fails, run with `--texto` or check OS microphone permissions and `config.py` (`IDIOMA_ESCUCHA`, thresholds).
- If web/search features fail, verify network access and any required API keys.
- For browser automation issues, confirm the Chrome/Brave debug profile and ports match your setup.

## Contributing

Issues and pull requests are welcome. Please:

- Avoid committing secrets, local paths that expose personal data, or large generated artifacts.
- Describe your change and how you tested it (OS, Python version).

## License

No license file is included yet. If you plan to publish this publicly, add a `LICENSE` (for example MIT) so others know how they may use it.