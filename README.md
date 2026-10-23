# ChatGPT to Obsidian Exporter

A reliable, local, privacy-preserving toolset designed to export your ChatGPT conversation history into clean, beautifully structured Markdown files tailored for an **Obsidian** vault on Windows 11.

---

## 🔍 Investigation Findings & Why Direct GET Returned 404

When you previously inspected Chrome DevTools and attempted:
- `GET /backend-api/conversations`: This succeeded because it lists thread summaries.
- `GET /backend-api/conversation/{id}` directly in a new tab: **Returned 404**.

### The Explanation:
1. **Header Requirement:** ChatGPT's single-conversation endpoint requires an `Authorization: Bearer <accessToken>` header on all requests.
2. **Address Bar Limitations:** Navigating directly to a URL via Chrome's address bar sends cookies, but *never* sends the `Authorization: Bearer` header. Cloudflare / ChatGPT masks unauthorized requests as `404 Not Found`.
3. **Local Active Session:** When you are logged into `https://chatgpt.com`, your browser maintains an active session accessible locally at `https://chatgpt.com/api/auth/session` containing your temporary session `accessToken`.
4. **Security Guarantee:** By running the extraction in your existing browser session, **you never have to copy, paste, or expose cookies, passwords, or authentication tokens**. Everything stays 100% on your machine.

---

## 📁 Project Structure

```
chatgpt_obsidian_exporter/
├── chatgpt_extractor_console.js   # In-browser extractor (runs in Chrome DevTools Console)
├── export_to_obsidian.py          # Python CLI processor (converts JSON/ZIP to Obsidian Markdown)
├── test_exporter.py               # Automated unit tests for ordering, filenames & resume
├── sample_chatgpt_export.json     # Test fixture with code blocks, math & tools
└── README.md                      # Complete guide & documentation
```

---

## 🚀 Quick Start: Method 1 (Direct In-Browser Save to Obsidian)

This is the fastest, simplest method. It writes `.md` files directly into your Obsidian Vault with a single click.

1. Open **Google Chrome** and ensure you are logged into [https://chatgpt.com](https://chatgpt.com).
2. Press `F12` (or `Ctrl + Shift + I`) to open **Developer Tools**, then switch to the **Console** tab.
3. Open [`chatgpt_extractor_console.js`](chatgpt_extractor_console.js), copy the entire code, paste it into the Console, and press `Enter`.
4. An **Obsidian History Exporter** HUD will appear in the bottom-right corner of your ChatGPT page:
   - **Step 1 (Verify first):** Click **🧪 Test Batch (5 Chats)**.
   - A Windows folder picker dialog will appear: select your target **Obsidian Vault folder** (e.g. `C:\Users\<YourUsername>\Documents\My Vault\ChatGPT` or your Obsidian folder).
   - The script will fetch the first 5 conversations, format them with Obsidian frontmatter, and save `.md` files directly into your folder.
   - Open Obsidian, inspect the 5 exported files, and verify message order, timestamps, and code blocks.
   - **Step 2 (Full Export):** Click **📦 Full Export (All)** to export your entire history across all pages.

---

## 🐍 Method 2: Python Exporter (Using JSON Dump or Official Export)

If you prefer to export a raw JSON dump or when your official ChatGPT data export arrives:

### 1. Generate the JSON Dump
- In the in-browser HUD (Method 1), select **Download complete JSON dump** and click **Test Batch** or **Full Export**.
- It will download `chatgpt_conversations_dump.json` to your `Downloads` folder.
- *(Alternatively, if OpenAI's official data export email arrives, you can use the official ZIP file directly).*

### 2. Run the Exporter
Open PowerShell in the `chatgpt_obsidian_exporter` directory and run:

```powershell
# Run a verification test batch (first 5 conversations)
python export_to_obsidian.py -i "$HOME\Downloads\chatgpt_conversations_dump.json" -d "C:\Path\To\Your\Obsidian\Vault" --test

# Run the complete export
python export_to_obsidian.py -i "$HOME\Downloads\chatgpt_conversations_dump.json" -d "C:\Path\To\Your\Obsidian\Vault"
```

If you omit the arguments, `python export_to_obsidian.py` will interactively prompt you for the file and folder paths.

---

## ✨ Features & Edge Cases Handled

- **Obsidian YAML Frontmatter**: Every file includes title, conversation ID, creation/update timestamps, tags (`#chatgpt-export`), and the model used (e.g. `gpt-4o`).
- **DAG Tree Traversal**: Follows the conversation tree backwards from `current_node` to ensure messages are rendered in exact chronological order without missing branches or duplicate turns.
- **Windows Safe Filenames**: Strips illegal characters (`< > : " / \ | ? *`), normalizes spacing, guards against DOS reserved names (`CON`, `PRN`, `NUL`), and truncates long titles to prevent `MAX_PATH` errors.
- **Deduplication**: Appends `(1)`, `(2)`, etc. if multiple chats share the exact same title.
- **Resumable**: Saves `_export_manifest.json` in your destination folder. Re-running the script automatically skips previously exported files.
- **Safe Overwriting**: By default, existing files are preserved. If `--force` is used, backups are created with `.bak` extensions unless `--no-backup` is specified.
- **Tools & Multimodal**: Preserves Python code blocks, code interpreter inputs/outputs, web browsing quotes, and attached image references.
- **Summary Report**: Writes `_export_summary.md` in the destination folder summarizing total exported, skipped, and failed items with wikilinks (`[[Chat Title]]`).

---

## 🧪 Automated Test Suite

To verify the parser, tree traversal, filename sanitization, and resume logic locally:

```powershell
python test_exporter.py
```
*(All 6 unit tests pass out of the box).*
