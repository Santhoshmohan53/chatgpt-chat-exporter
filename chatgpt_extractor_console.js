/**
 * ChatGPT to Obsidian Browser Extractor
 * =====================================
 * Run this script in the Chrome DevTools Console (F12) while on https://chatgpt.com.
 * 
 * WHY THIS WORKS:
 * - Direct navigation to /backend-api/conversation/{id} returns 404 because ChatGPT
 *   requires an 'Authorization: Bearer <token>' header on detail requests.
 * - This script automatically reads your current active session token via /api/auth/session
 *   locally inside your browser. No passwords, tokens, or credentials ever leave your machine.
 * 
 * FEATURES:
 * 1. Safe in-page floating modal with progress indicators.
 * 2. Phase 3 Test Batch mode (exports first 5 conversations) or Full Export mode.
 * 3. Choice of Direct Save to Obsidian Vault (via File System Access API) or Download JSON Dump.
 * 4. Automatic pagination through all pages of your conversation history.
 * 5. Complete message tree traversal (preserves order, roles, tools, and code blocks).
 * 6. Polite rate limiting & automatic retry with exponential backoff on transient errors.
 */

(async function () {
    'use strict';

    // Remove any previous instance of the UI overlay
    const existing = document.getElementById('chatgpt-obsidian-exporter-hud');
    if (existing) existing.remove();

    console.log("%c[Obsidian Exporter] Initializing...", "color: #10a37f; font-weight: bold; font-size: 14px;");

    // 1. Authenticate locally via active session
    let token = null;
    try {
        const sessionRes = await fetch('/api/auth/session');
        if (!sessionRes.ok) throw new Error(`HTTP ${sessionRes.status}`);
        const sessionData = await sessionRes.json();
        token = sessionData.accessToken;
        if (!token) throw new Error("No accessToken found in session payload.");
        console.log("%c[Obsidian Exporter] ✅ Session authenticated successfully.", "color: #10a37f;");
    } catch (err) {
        console.error("[Obsidian Exporter] ❌ Failed to acquire session token:", err);
        alert("Could not detect an active ChatGPT session. Make sure you are logged into https://chatgpt.com.");
        return;
    }

    // 2. Create Floating HUD Overlay
    const hud = document.createElement('div');
    hud.id = 'chatgpt-obsidian-exporter-hud';
    hud.style.cssText = `
        position: fixed;
        bottom: 24px;
        right: 24px;
        width: 440px;
        max-height: 85vh;
        background: #1e1e2e;
        color: #cdd6f4;
        border-radius: 12px;
        box-shadow: 0 12px 36px rgba(0,0,0,0.45);
        z-index: 999999;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        font-size: 13px;
        line-height: 1.5;
        border: 1px solid #313244;
        display: flex;
        flex-direction: column;
        overflow: hidden;
    `;

    hud.innerHTML = `
        <div style="background: #181825; padding: 14px 18px; border-bottom: 1px solid #313244; display: flex; justify-content: space-between; align-items: center;">
            <div style="display: flex; align-items: center; gap: 8px;">
                <span style="font-size: 18px;">💎</span>
                <span style="font-weight: 700; font-size: 14px; color: #cdd6f4;">Obsidian History Exporter</span>
            </div>
            <button id="exporter-close-btn" style="background: transparent; border: none; color: #a6adc8; cursor: pointer; font-size: 16px;">✖</button>
        </div>
        <div style="padding: 16px; overflow-y: auto; flex: 1;">
            <div style="background: #11111b; border-radius: 8px; padding: 10px 12px; margin-bottom: 14px; border: 1px solid #313244;">
                <span style="color: #a6e3a1; font-weight: bold;">● Logged in</span>
                <span style="color: #6c7086; margin-left: 6px;">| Local privacy mode active</span>
            </div>

            <div style="margin-bottom: 14px;">
                <label style="display: block; font-weight: 600; margin-bottom: 6px; color: #bac2de;">Export Mode:</label>
                <div style="display: flex; gap: 8px;">
                    <button id="btn-test-batch" style="flex: 1; padding: 10px; background: #89b4fa; color: #11111b; font-weight: 600; border: none; border-radius: 6px; cursor: pointer;">
                        🧪 Test Batch (5 Chats)
                    </button>
                    <button id="btn-full-export" style="flex: 1; padding: 10px; background: #a6e3a1; color: #11111b; font-weight: 600; border: none; border-radius: 6px; cursor: pointer;">
                        📦 Full Export (All)
                    </button>
                </div>
            </div>

            <div style="margin-bottom: 14px;">
                <label style="display: block; font-weight: 600; margin-bottom: 6px; color: #bac2de;">Destination Strategy:</label>
                <div style="display: flex; flex-direction: column; gap: 6px;">
                    <label style="display: flex; align-items: center; gap: 6px; cursor: pointer;">
                        <input type="radio" name="export-target" value="folder" checked>
                        <span>Direct save to local folder (Obsidian Vault via Folder Picker)</span>
                    </label>
                    <label style="display: flex; align-items: center; gap: 6px; cursor: pointer;">
                        <input type="radio" name="export-target" value="json">
                        <span>Download complete JSON dump (for Python converter)</span>
                    </label>
                </div>
            </div>

            <div id="progress-container" style="display: none; margin-bottom: 14px;">
                <div style="display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 4px;">
                    <span id="progress-status" style="color: #89b4fa; font-weight: 600;">Preparing...</span>
                    <span id="progress-pct" style="color: #a6adc8;">0%</span>
                </div>
                <div style="background: #313244; height: 8px; border-radius: 4px; overflow: hidden;">
                    <div id="progress-bar" style="background: linear-gradient(90deg, #89b4fa, #a6e3a1); width: 0%; height: 100%; transition: width 0.2s;"></div>
                </div>
            </div>

            <div style="margin-top: 10px;">
                <label style="display: block; font-weight: 600; margin-bottom: 4px; color: #bac2de;">Live Activity Log:</label>
                <div id="exporter-logs" style="background: #11111b; border: 1px solid #313244; border-radius: 6px; padding: 8px 10px; height: 130px; overflow-y: auto; font-family: monospace; font-size: 11px; color: #a6adc8;">
                    Ready. Click 'Test Batch' to verify or 'Full Export' to begin.
                </div>
            </div>
        </div>
    `;

    document.body.appendChild(hud);

    const logBox = document.getElementById('exporter-logs');
    const progressContainer = document.getElementById('progress-container');
    const progressBar = document.getElementById('progress-bar');
    const progressStatus = document.getElementById('progress-status');
    const progressPct = document.getElementById('progress-pct');

    function log(msg, color = "#cdd6f4") {
        const time = new Date().toLocaleTimeString();
        const p = document.createElement('div');
        p.style.color = color;
        p.textContent = `[${time}] ${msg}`;
        logBox.appendChild(p);
        logBox.scrollTop = logBox.scrollHeight;
    }

    document.getElementById('exporter-close-btn').onclick = () => hud.remove();

    // Helper: Windows safe filename
    function sanitizeFilename(name, maxLength = 80) {
        if (!name || !name.trim()) return "Untitled Conversation";
        let clean = name.replace(/[<>:"/\\|?*\x00-\x1f]/g, "-");
        clean = clean.replace(/-+/g, "-").replace(/\s+/g, " ").trim();
        clean = clean.replace(/^[.\s\-]+|[.\s\-]+$/g, "");
        const stem = clean.split('.')[0].toUpperCase();
        const reserved = new Set(["CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"]);
        if (reserved.has(stem)) clean = "_" + clean;
        if (!clean) clean = "Untitled";
        if (clean.length > maxLength) clean = clean.substring(0, maxLength).replace(/[.\s\-]+$/, "");
        return clean;
    }

    // Helper: Delay to prevent rate limiting
    const sleep = ms => new Promise(r => setTimeout(r, ms));

    // Helper: Fetch conversation metadata list with pagination
    async function fetchAllConversationMetadata(limitPerPage = 50, maxTotal = null) {
        let conversations = [];
        let offset = 0;
        let hasMore = true;

        log(`Fetching conversation list...`);
        while (hasMore) {
            const url = `/backend-api/conversations?offset=${offset}&limit=${limitPerPage}&order=updated`;
            let res = null;
            let retries = 3;

            while (retries > 0) {
                try {
                    res = await fetch(url, {
                        headers: {
                            'Authorization': `Bearer ${token}`,
                            'Content-Type': 'application/json'
                        }
                    });
                    if (res.status === 429) {
                        log(`Rate limit reached, pausing for 5 seconds...`, "#f9e2af");
                        await sleep(5000);
                        retries--;
                        continue;
                    }
                    if (!res.ok) throw new Error(`HTTP ${res.status}`);
                    break;
                } catch (e) {
                    retries--;
                    if (retries === 0) throw e;
                    await sleep(2000);
                }
            }

            const data = await res.json();
            const items = data.items || [];
            conversations.push(...items);
            log(`Found ${conversations.length} conversation summaries...`);

            if (maxTotal && conversations.length >= maxTotal) {
                conversations = conversations.slice(0, maxTotal);
                break;
            }

            if (items.length < limitPerPage || offset + limitPerPage >= data.total) {
                hasMore = false;
            } else {
                offset += limitPerPage;
                await sleep(500); // polite pause between page queries
            }
        }
        return conversations;
    }

    // Helper: Fetch single conversation detail
    async function fetchConversationDetail(convId) {
        const url = `/backend-api/conversation/${convId}`;
        let retries = 3;
        while (retries > 0) {
            try {
                const res = await fetch(url, {
                    headers: {
                        'Authorization': `Bearer ${token}`,
                        'Content-Type': 'application/json'
                    }
                });
                if (res.status === 429) {
                    await sleep(4000);
                    retries--;
                    continue;
                }
                if (!res.ok) throw new Error(`HTTP ${res.status}`);
                return await res.json();
            } catch (e) {
                retries--;
                if (retries === 0) throw e;
                await sleep(1500);
            }
        }
    }

    // Helper: Convert conversation mapping to Obsidian Markdown
    function convertToMarkdown(conv) {
        const title = conv.title || "Untitled Conversation";
        const convId = conv.id || conv.conversation_id || "unknown_id";
        const createTime = conv.create_time ? new Date(conv.create_time * 1000).toISOString() : new Date().toISOString();
        const updateTime = conv.update_time ? new Date(conv.update_time * 1000).toISOString() : createTime;
        const mapping = conv.mapping || {};
        const currentNode = conv.current_node;

        // Traverse tree backwards from current_node to root
        let messages = [];
        if (currentNode && mapping[currentNode]) {
            let curr = currentNode;
            const visited = new Set();
            while (curr && mapping[curr] && !visited.has(curr)) {
                visited.add(curr);
                const node = mapping[curr];
                if (node.message) messages.push(node.message);
                curr = node.parent;
            }
            messages.reverse();
        } else {
            // Fallback: root nodes
            const rootIds = Object.keys(mapping).filter(k => !mapping[k].parent);
            const visited = new Set();
            function dfs(nid) {
                if (!nid || visited.has(nid) || !mapping[nid]) return;
                visited.add(nid);
                if (mapping[nid].message) messages.push(mapping[nid].message);
                (mapping[nid].children || []).forEach(dfs);
            }
            rootIds.forEach(dfs);
        }

        let model = "unknown";
        for (const m of messages) {
            if (m.author && m.author.role === "assistant") {
                model = (m.metadata && (m.metadata.model_slug || m.metadata.model)) || model;
                if (model !== "unknown") break;
            }
        }

        const chatgptUrl = convId && convId !== "unknown_id" ? `https://chatgpt.com/c/${convId}` : "";

        const lines = [
            "---",
            `title: "${title.replace(/"/g, '\\"')}"`,
            `conversation_id: "${convId}"`,
            `url: "${chatgptUrl}"`,
            `created: ${createTime}`,
            `updated: ${updateTime}`,
            `model: "${model}"`,
            "tags:",
            "  - chatgpt-export",
            "---",
            "",
            `# ${title}`,
            "",
            "> [!INFO] Conversation Details",
            `> - **Created**: ${createTime.replace('T', ' ').slice(0, 19)} UTC`,
            `> - **Model**: \`${model}\``,
            chatgptUrl ? `> - **Link**: [${chatgptUrl}](${chatgptUrl})` : "",
            `> - **ID**: \`${convId}\``,
            "",
            "---",
            ""
        ].filter(Boolean);

        // Helper to clean internal search and citation tags
        function cleanTags(text) {
            if (!text) return "";
            // Replace <Link url="..." title="..."/> with Markdown link
            let out = text.replace(/<Link\s+[^>]*?url="([^"]+)"[^>]*?title="([^"]+)"[^>]*?\/?>/g, "[$2]($1)");
            out = out.replace(/<Link\s+[^>]*?title="([^"]+)"[^>]*?url="([^"]+)"[^>]*?\/?>/g, "[$1]($2)");
            out = out.replace(/<Link\s+[^>]*?url="([^"]+)"[^>]*?\/?>/g, "<$1>");
            // Strip <Cite refs={[...]}/>
            out = out.replace(/<Cite\s+refs=\{[^}]*\}\s*\/?>/g, "");
            // Clean up spacing around punctuation
            out = out.replace(/[ \t]+([.,;:])/, "$1");
            return out.trim();
        }

        const renderedTurns = [];

        for (const msg of messages) {
            const role = (msg.author && msg.author.role) ? msg.author.role.toLowerCase() : "unknown";
            const timeStr = msg.create_time ? new Date(msg.create_time * 1000).toISOString().replace('T', ' ').slice(0, 19) + " UTC" : "Unknown Time";
            
            // Check code in metadata
            let code = "";
            if (msg.metadata && msg.metadata.aggregate_result && msg.metadata.aggregate_result.code) {
                code = msg.metadata.aggregate_result.code.trim();
            }

            // Body text
            let body = "";
            const content = msg.content;
            if (content) {
                const cType = content.content_type || "text";
                const parts = content.parts || [];
                const formatted = parts.map(p => {
                    if (typeof p === "string") return p;
                    if (typeof p === "object" && p.content_type === "image_asset_pointer") {
                        return `\n> 🖼️ *[Attached Image: \`${p.asset_pointer || "image"}\`]*\n`;
                    }
                    return JSON.stringify(p);
                }).join("");

                if (cType === "execution_output") body = `\n\`\`\`\n${formatted.trim()}\n\`\`\`\n`;
                else if (cType === "code") body = `\n\`\`\`${content.language || "python"}\n${(content.text || formatted).trim()}\n\`\`\`\n`;
                else body = cleanTags(formatted);
            }

            // Skip empty intermediate turns (e.g. empty search triggers or thought buffers)
            if (!body && !code) continue;

            let header = `### 💬 ${role.toUpperCase()}`;
            if (role === "user") header = "### 👤 User";
            else if (role === "assistant") header = `### 🤖 Assistant (${(msg.metadata && msg.metadata.model_slug) || model})`;
            else if (role === "tool") header = `### 🛠️ Tool: ${(msg.author && msg.author.name) || "Tool"}`;

            const turnLines = [header, `*${timeStr}*\n`];
            if (code) turnLines.push(`\`\`\`python\n${code}\n\`\`\`\n`);
            if (body) turnLines.push(body);
            turnLines.push("\n---\n");

            const turnText = turnLines.join("\n");

            // Deduplication: if previous turn is also assistant and current body is a duplicate or substring
            if (renderedTurns.length > 0 && role === "assistant" && renderedTurns[renderedTurns.length - 1].role === "assistant") {
                const prevBody = renderedTurns[renderedTurns.length - 1].body;
                if (body && prevBody.includes(body)) {
                    continue; // Skip redundant partial suffix
                }
                if (prevBody && body.includes(prevBody)) {
                    // Current is the full response; replace the partial predecessor
                    renderedTurns[renderedTurns.length - 1] = { role, body, text: turnText };
                    continue;
                }
            }

            renderedTurns.push({ role, body, text: turnText });
        }

        for (const turn of renderedTurns) {
            lines.push(turn.text);
        }

        return lines.join("\n");
    }

    // Helper: Trigger browser file download
    function downloadBlob(content, filename, type = "application/json") {
        const blob = new Blob([content], { type });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(a.href);
    }

    // Core Execution Handler
    async function runExport(isTestBatch) {
        document.getElementById('btn-test-batch').disabled = true;
        document.getElementById('btn-full-export').disabled = true;
        progressContainer.style.display = "block";

        const targetStrategy = document.querySelector('input[name="export-target"]:checked').value;
        const maxChats = isTestBatch ? 5 : null;

        let dirHandle = null;
        if (targetStrategy === "folder") {
            try {
                log("Prompting for Obsidian Vault folder...", "#89b4fa");
                dirHandle = await window.showDirectoryPicker({
                    id: "obsidian-chatgpt-export",
                    mode: "readwrite"
                });
                log(`Selected folder: ${dirHandle.name}`, "#a6e3a1");
            } catch (e) {
                log("Folder selection cancelled or failed. Aborting.", "#f38ba8");
                document.getElementById('btn-test-batch').disabled = false;
                document.getElementById('btn-full-export').disabled = false;
                return;
            }
        }

        try {
            // 1. Fetch metadata list
            const summaries = await fetchAllConversationMetadata(50, maxChats);
            const total = summaries.length;
            log(`Starting extraction of ${total} conversation details...`, "#89b4fa");

            const fullConversations = [];
            let exportedCount = 0;
            let skippedCount = 0;
            let failedCount = 0;
            const exportedFilenames = new Set();

            for (let i = 0; i < total; i++) {
                const item = summaries[i];
                const pct = Math.round(((i + 1) / total) * 100);
                progressBar.style.width = `${pct}%`;
                progressPct.textContent = `${pct}%`;
                progressStatus.textContent = `[${i + 1}/${total}] ${item.title || "Chat"}`;

                log(`[${i + 1}/${total}] Fetching: "${item.title}"...`);

                try {
                    const detail = await fetchConversationDetail(item.id);
                    fullConversations.push(detail);

                    if (targetStrategy === "folder" && dirHandle) {
                        const md = convertToMarkdown(detail);
                        const baseName = sanitizeFilename(detail.title || "Untitled Conversation");
                        let fileName = `${baseName}.md`;
                        let counter = 1;

                        while (exportedFilenames.has(fileName)) {
                            fileName = `${baseName} (${counter}).md`;
                            counter++;
                        }
                        exportedFilenames.add(fileName);

                        const fileHandle = await dirHandle.getFileHandle(fileName, { create: true });
                        const writable = await fileHandle.createWritable();
                        await writable.write(md);
                        await writable.close();
                        exportedCount++;
                    }

                    // Polite pause to avoid any aggressive rate-limits
                    await sleep(900);
                } catch (err) {
                    failedCount++;
                    log(`❌ Error fetching conversation ${item.id}: ${err.message}`, "#f38ba8");
                }
            }

            // Summary writing
            if (targetStrategy === "folder" && dirHandle) {
                const summaryContent = [
                    "# ChatGPT Obsidian Export Summary",
                    "",
                    `- **Export Time**: ${new Date().toISOString()}`,
                    `- **Mode**: ${isTestBatch ? 'Test Batch (5 Chats)' : 'Full Export'}`,
                    `- **Total Evaluated**: ${total}`,
                    `- **Exported**: ${exportedCount}`,
                    `- **Failed**: ${failedCount}`,
                    "",
                    "## Exported Files",
                    "",
                    ...Array.from(exportedFilenames).map(f => `- [[${f.replace('.md', '')}]]`)
                ].join("\n");

                const sumHandle = await dirHandle.getFileHandle("_export_summary.md", { create: true });
                const sw = await sumHandle.createWritable();
                await sw.write(summaryContent);
                await sw.close();

                log(`✅ Saved ${exportedCount} Markdown files into '${dirHandle.name}'!`, "#a6e3a1");
                alert(`Export Complete! ${exportedCount} conversations saved into your selected Obsidian folder.`);
            } else {
                // Download raw JSON dump
                const dumpJson = JSON.stringify(fullConversations, null, 2);
                const outName = `chatgpt_conversations_dump_${Date.now()}.json`;
                downloadBlob(dumpJson, outName, "application/json");
                log(`✅ Downloaded complete JSON dump: ${outName}`, "#a6e3a1");
                alert(`JSON Dump Downloaded! You can now run:\npython export_to_obsidian.py -i ${outName} -d "C:\\path\\to\\vault"`);
            }

        } catch (e) {
            log(`❌ Export failed: ${e.message}`, "#f38ba8");
            console.error(e);
        } finally {
            document.getElementById('btn-test-batch').disabled = false;
            document.getElementById('btn-full-export').disabled = false;
            progressStatus.textContent = "Finished";
        }
    }

    document.getElementById('btn-test-batch').onclick = () => runExport(true);
    document.getElementById('btn-full-export').onclick = () => runExport(false);

})();
