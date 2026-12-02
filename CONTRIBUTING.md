# Contributing to Personal Diary

Contributions, bug reports, and feature ideas are welcome!

## Local Development Setup

1. Fork and clone the repository:
   ```powershell
   git clone https://github.com/0x-bala/personal-diary.git
   cd personal-diary
   ```
2. Create a virtual environment and install dependencies:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
3. Run the test suite before and after making changes:
   ```powershell
   pytest -v
   ```

## Pull Request Guidelines

- Keep changes focused and well-tested.
- Never commit personal secrets, tokens, or encrypted diary data.
- Preserve zero-knowledge encryption guarantees (no plaintext or entry metadata in filenames, logs, or Git commits).
