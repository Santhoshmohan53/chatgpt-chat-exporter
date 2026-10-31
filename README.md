# ChatGPT to Obsidian Exporter & Web Downloader

A reliable, local, privacy-preserving toolset designed to export your ChatGPT conversation history into clean, beautifully structured Markdown files tailored for an **Obsidian** vault and your **Windows Desktop**.

---

## 🚀 Key Upgrades in this Release

1. **Incremental / Delta Sync**: Automatically identifies the most recent export timestamp and chat ID from the last successful run (from `_export_manifest.json` or fallback scan of vault notes).
2. **Web API Downloader (`--web`)**: Pages through your live ChatGPT conversations (`/backend-api/conversations`), immediately halts pagination upon reaching conversations older than your high-water mark, and downloads only new or updated chats.
3. **Desktop & Vault Dual-Save**:
   - Saves individual new chats directly onto the Desktop (`ChatGPT-<title>-<YYYYMMDD-HHMM>.md`) containing Number, Date, Time, Chat ID, Conversation ID, Title, User Input (`## Prompt:`), and AI Response (`## Response:`).
   - Mirrors and uploads the entire collection into your Obsidian Vault (`09 - ChatGPT Conversations`) with complete YAML frontmatter.
4. **Interactive Dashboard**: Automatically initializes or refreshes `ChatGPT Dashboard.md` with Dataview queries.
5. **Zero External Dependencies**: Pure Python 3.10+ standard library.

---

## 📁 Project Structure

```
chatgpt_obsidian_exporter/
├── chatgpt_extractor_console.js   # In-browser extractor (Chrome DevTools Console)
├── export_to_obsidian.py          # Python downloader & exporter CLI
├── test_exporter.py               # Automated unit tests (11 passing tests)
├── sample_chatgpt_export.json     # Test fixture
└── README.md                      # Complete guide & documentation
```

---

## 🐍 Usage: Incremental Live Web Download

To download only conversations created or updated since your last export:

```powershell
# 1. (Optional) Set your Bearer token as an environment variable
$env:CHATGPT_ACCESS_TOKEN = "your_bearer_token_here"

# 2. Run the incremental download
python export_to_obsidian.py --web

# Or pass the token directly:
python export_to_obsidian.py --web --token "your_bearer_token"

# Test batch (download only first 5 recent chats):
python export_to_obsidian.py --web --test --test-count 5
```

> **How to get your Bearer token in 3 seconds:**
> 1. Log into [chatgpt.com](https://chatgpt.com).
> 2. Press `F12` (or `Ctrl + Shift + I`) and switch to the **Console** tab.
> 3. Paste and run:
>    ```javascript
>    (await (await fetch('/api/auth/session')).json()).accessToken
>    ```
> 4. Copy the output string and supply it to the script.

---

## 📦 Usage: Offline JSON / ZIP File Export

If exporting from a downloaded `chatgpt_conversations_dump.json` or OpenAI's official export ZIP:

```powershell
# Incremental export from JSON file
python export_to_obsidian.py -i "$HOME\Downloads\chatgpt_conversations_dump.json"

# Force re-export of all conversations:
python export_to_obsidian.py -i "$HOME\Downloads\chatgpt_conversations_dump.json" --force-full-scan
```

---

## 📱 Obsidian Setup Guide (Post-Import)

After running the script, install these plugins for the best experience:

### Essential Plugins

| Plugin | Why | Install |
|--------|-----|---------|
| **Dataview** | Powers the dashboard queries in `ChatGPT Dashboard.md` | Community plugins → search "Dataview" |
| **Tag Wrangler** | Rename/merge tags across all imported notes | Community plugins → search "Tag Wrangler" |
| **Graph Analysis** | Visualise connections between your notes | Community plugins → search "Graph Analysis" |
| **Quick Switcher++** | Fast navigation across 1000+ new notes | Community plugins → search "Quick Switcher++" |

### Recommended Settings After Import

#### 1. Dataview Configuration
- Navigate to **Settings** → **Dataview**.
- Enable **Enable JavaScript Queries** (`DataviewJS`).
- Enable **Enable Inline Queries**.
- Set **Date Format** to `yyyy-MM-dd`.
- Open `ChatGPT Dashboard.md` inside your vault to view live aggregate statistics, recent conversations, models used, and category breakdowns.

#### 2. Editor & Appearance
- Navigate to **Settings** → **Editor**.
- Enable **Show frontmatter** so conversation metadata (date, time, model, URL, conversation ID) remains visible in preview mode.
- Turn off **Strict line breaks** to ensure code blocks and formatted AI responses render naturally.

#### 3. Graph View & Graph Analysis
- In **Graph View**, filter notes using `-#chatgpt-export` if you prefer to keep your main knowledge graph uncluttered by AI conversation threads.
- Alternatively, assign a distinct color group (e.g. green or cyan) to `#chatgpt-export` to visualize conversation clusters and topic bridges.
- Set **Link Distance** to `150` and **Repel Strength** to `10` for optimal readability.

#### 4. Quick Switcher++
- Set hotkey `Ctrl + O` (Windows) to open **Quick Switcher++: Open**.
- Enable **Show Headings** and **Show Symbols** in Quick Switcher++ settings for instant leaping into specific `## Prompt:` or `## Response:` blocks.

---

## 🧪 Automated Test Suite

```powershell
python -m unittest discover -s . -p "test_*.py"
```
*(All 11 automated unit and integration tests pass).*
