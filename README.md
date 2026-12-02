# Personal Diary (Encrypted Windows Desktop App)

A private, offline-first personal diary desktop application for Windows built with Python, PySide6 (Qt), AES-256-GCM encryption (`scrypt`), Windows Credential Manager (`keyring`), and private GitHub cloud sync.

---

## Download (Windows x64)

Download the latest standalone **`PersonalDiary.exe`** from the GitHub Releases page:

- **[Download PersonalDiary.exe (v1.0.0)](https://github.com/0x-bala/personal-diary/releases/tag/v1.0.0)** — double-click to run, no Python installation required.

---

## Features

- **Zero-Knowledge Encryption:** Every entry is encrypted locally with **AES-256-GCM** using a 256-bit Data Encryption Key wrapped with **scrypt** (`n=32768, r=8, p=1`) and random 16-byte salts before saving locally or uploading to GitHub.
- **Opaque Cloud Storage:** Entry files are named by random UUID (`entries/<uuid>.enc`). No diary text, titles, tags, or dates ever appear in filenames or Git commit messages.
- **Master Password + Recovery Key:** Lock/unlock with your master password, auto-lock after inactivity, and recover access with your 24-character Recovery Key.
- **Offline-First GitHub Sync:** Saves locally first, then syncs on startup, after saving, or when clicking **Sync now**.
- **Conflict Preservation:** If the same entry is modified on two different computers, both copies are preserved (`(Conflict Copy)`).
- **Rich Diary Editor:** Title, editable date & time, timezone-aware `created_at` / `updated_at` timestamps, mood, tags, Bold / Italic / Underline / Bullet Lists, auto-save while typing, live word & character count, live clock, calendar highlighting, search & filters, Dark/Light themes, and PDF export.
- **Encrypted 30-Day Trash:** Soft-deleted entries stay encrypted in Trash for 30 days with preview and restore options before automatic permanent removal.

---

## Security & Recovery Warning

- Your GitHub Personal Access Token is stored **only in Windows Credential Manager** via `keyring` — never in source code, `.exe`, config files, or logs.
- Sync is **strictly refused** if the target GitHub repository is public.
- **IMPORTANT:** Save your **Recovery Key** during first-run setup. Losing **both** your master password and your recovery key makes your encrypted entries permanently unrecoverable.

---

## Step-by-Step: Create Your Private GitHub Repository & Token

> Keep your **application source code repository** (optional, for GitHub Actions builds) separate from your **private diary data repository**.

1. **Create a Private Data Repository**
   - Sign in to GitHub and click **+ → New repository**.
   - Name it (for example, `my-diary-vault`).
   - Select **Private** (mandatory — the app refuses public repositories).
   - Click **Create repository**.

2. **Create a Fine-Grained Personal Access Token**
   - Go to **GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
   - Under **Repository access**, select **Only select repositories** and choose `my-diary-vault`.
   - Under **Repository permissions → Contents**, choose **Read and write**.
   - Click **Generate token** and copy it.
   - Paste it into the Personal Diary setup wizard (it is saved directly to Windows Credential Manager).

---

## Running From Source (Windows)

1. Install Python 3.12+ (make sure **Add Python to PATH** is checked).
2. Open PowerShell in the project folder and run:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   python -m src.main
   ```

---

## Building `PersonalDiary.exe` Locally

Double-click **`build.bat`** (or run `.\build.bat` in Command Prompt / PowerShell).
It will:
1. Create `.venv` and install `requirements.txt`.
2. Run the unit tests with `pytest`.
3. Package a single standalone executable at `dist\PersonalDiary.exe`.

---

## Building via GitHub Actions

Push this source code repository (separate from your private diary data repository) to GitHub.
The workflow in `.github/workflows/build-windows-exe.yml` automatically runs `pytest` and builds `PersonalDiary.exe` on `windows-latest`, uploading it as a downloadable artifact (`PersonalDiary-Windows-x64`).

---

## Running Tests

```powershell
pytest -v
```

---

## Contributing & License

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and guidelines.

Licensed under the [MIT License](LICENSE).
