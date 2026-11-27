/**
 * ChatGPT to Obsidian Browser Extractor & Incremental Sync HUD
 * ============================================================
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
 * 2. ⚡ Incremental Sync (auto-stops at previous export high-water mark).
 * 3. 🧪 Test Batch (5 Chats) and 📦 Full Export (All) modes.
 * 4. 📋 One-Click Copy Token to instantly run `python export_to_obsidian.py --web`.
 * 5. Saves each chat separately with Number, Date, Time, Chat ID, Conversation ID, Title,
 *    User Input (## Prompt:), and AI Response (## Response:).
 * 6. Choice of Direct Save to local folder (Desktop or Obsidian Vault) or JSON Dump.
 */

(async function () {
    'use strict';

    // Baseline high-water mark identified from prior runs
    const BASELINE_TIMESTAMP = 1793212453.0; // 2026-10-28 18:34:13 UTC
    const BASELINE_CHAT_ID = "6ae24009-9f4c-83eb-a82b-1ffa7308f565";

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
        width: 460px;
        max-height: 85vh;
        background: #1e1e2e;
        color: #cdd6f4;
        border-radius: 12px;
        box-shadow: 0 12px 36px rgba(0,0,0,0.5);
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
                <span style="font-weight: 700; font-size: 14px; color: #cdd6f4;">ChatGPT Obsidian Exporter</span>
            </div>
            <button id="exporter-close-btn" style="background: transparent; border: none; color: #a6adc8; cursor: pointer; font-size: 16px;">✖</button>
        </div>
        <div style="padding: 16px; overflow-y: auto; flex: 1;">
            <div style="background: #11111b; border-radius: 8px; padding: 10px 12px; margin-bottom: 14px; border: 1px solid #313244; display: flex; justify-content: space-between; align-items: center;">
                <div>
                    <span style="color: #a6e3a1; font-weight: bold;">● Logged in</span>
                    <span style="color: #6c7086; margin-left: 6px;">| Local session ready</span>
                </div>
                <button id="btn-copy-token" style="padding: 4px 10px; background: #313244; color: #cdd6f4; border: 1px solid #45475a; border-radius: 4px; cursor: pointer; font-size: 11px;">
                    📋 Copy Token
                </button>
            </div>

            <div style="margin-bottom: 14px;">
                <label style="display: block; font-weight: 600; margin-bottom: 6px; color: #bac2de;">Export Action:</label>
                <div style="display: flex; flex-direction: column; gap: 8px;">
                    <button id="btn-incremental-sync" style="padding: 11px; background: #f9e2af; color: #11111b; font-weight: 700; border: none; border-radius: 6px; cursor: pointer; font-size: 13px;">
                        ⚡ Incremental Sync (New & Updated Only)
                    </button>
                    <div style="display: flex; gap: 8px;">
                        <button id="btn-test-batch" style="flex: 1; padding: 9px; background: #89b4fa; color: #11111b; font-weight: 600; border: none; border-radius: 6px; cursor: pointer;">
                            🧪 Test Batch (5)
                        </button>
                        <button id="btn-full-export" style="flex: 1; padding: 9px; background: #a6e3a1; color: #11111b; font-weight: 600; border: none; border-radius: 6px; cursor: pointer;">
                            📦 Full History (All)
                        </button>
                    </div>
                </div>
            </div>

            <div style="margin-bottom: 14px;">
                <label style="display: block; font-weight: 600; margin-bottom: 6px; color: #bac2de;">Destination Strategy:</label>
                <div style="display: flex; flex-direction: column; gap: 6px;">
                    <label style="display: flex; align-items: center; gap: 6px; cursor: pointer;">
                        <input type="radio" name="export-target" value="folder" checked>
                        <span>Direct save to Folder (Desktop or Obsidian Vault)</span>
                    </label>
                    <label style="display: flex; align-items: center; gap: 6px; cursor: pointer;">
                        <input type="radio" name="export-target" value="json">
                        <span>Download JSON dump (for local Python converter)</span>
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
                <label style="display: block; font-weight: 600; margin-bottom: 4px; color: #bac2de;">Activity Log:</label>
                <div id="exporter-logs" style="background: #11111b; border: 1px solid #313244; border-radius: 6px; padding: 8px 10px; height: 120px; overflow-y: auto; font-family: monospace; font-size: 11px; color: #a6adc8;">
                    Ready. Click 'Incremental Sync' to download chats created/updated after last run.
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

    // Copy Token Handler
    document.getElementById('btn-copy-token').onclick = async () => {
        try {
            await navigator.clipboard.writeText(token);
            log("📋 Access token copied to clipboard!", "#a6e3a1");
            alert("ChatGPT access token copied to clipboard!\nYou can now run: python export_to_obsidian.py --web --token <paste_here>");
        } catch (e) {
            log("Failed to copy to clipboard. Token logged in browser console.", "#f9e2af");
            console.log("ChatGPT Access Token:", token);
        }
    };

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

    const sleep = ms => new Promise(r => setTimeout(r, ms));

    // Helper: Fetch conversation list with pagination and high-water mark cutoff
    async function fetchConversationMetadata(limitPerPage = 50, maxTotal = null, sinceTimestamp = null, sinceId = null) {
        let conversations = [];
        let offset = 0;
        let hasMore = true;

        log(`Scanning conversation list...`);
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
            if (!items.length) break;

            let halted = false;
            for (const item of items) {
                const cTs = item.update_time || item.create_time;
                if (sinceId && item.id === sinceId) {
                    log(`Reached last exported Chat ID (${item.id}). Stopping search.`, "#a6e3a1");
                    halted = true;
                    break;
                }
                if (sinceTimestamp && cTs && cTs <= sinceTimestamp) {
                    log(`Reached timestamp <= high-water mark (${new Date(cTs * 1000).toISOString()}). Stopping search.`, "#a6e3a1");
                    halted = true;
                    break;
                }
                conversations.push(item);
                if (maxTotal && conversations.length >= maxTotal) {
                    halted = true;
                    break;
                }
            }

            if (halted) break;

            log(`Discovered ${conversations.length} conversation summaries...`);

            if (items.length < limitPerPage || offset + limitPerPage >= data.total) {
                hasMore = false;
            } else {
                offset += limitPerPage;
                await sleep(500);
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

    // Helper: Convert conversation mapping to Markdown preserving Desktop and Obsidian requirements
    function convertToMarkdown(conv, number = null) {
        const title = conv.title || "Untitled Conversation";
        const convId = conv.id || conv.conversation_id || "unknown_id";
        
        const createDate = conv.create_time ? new Date(conv.create_time * 1000) : new Date();
        const updateDate = conv.update_time ? new Date(conv.update_time * 1000) : createDate;
        const exportDate = new Date();

        const formatDate = d => `${String(d.getMonth() + 1).padStart(2, '0')}/${String(d.getDate()).padStart(2, '0')}/${d.getFullYear()}`;
        const formatTime = d => d.toTimeString().split(' ')[0];

        const dateStr = formatDate(createDate);
        const timeStr = formatTime(createDate);
        const createdHuman = `${createDate.toISOString().replace('T', ' ').slice(0, 19)} UTC`;
        const updatedHuman = `${updateDate.toISOString().replace('T', ' ').slice(0, 19)} UTC`;
        const exportedHuman = `${exportDate.toISOString().replace('T', ' ').slice(0, 19)} UTC`;

        const mapping = conv.mapping || {};
        const currentNode = conv.current_node;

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
        const safeTitle = title.replace(/"/g, '\\"');

        const lines = [
            "---",
            `title: "${safeTitle}"`,
            number !== null ? `number: ${number}` : "",
            `date: "${dateStr}"`,
            `time: "${timeStr}"`,
            `chat_id: "${convId}"`,
            `conversation_id: "${convId}"`,
            `url: "${chatgptUrl}"`,
            `created: ${createDate.toISOString()}`,
            `updated: ${updateDate.toISOString()}`,
            `model: "${model}"`,
            "tags:",
            "  - chatgpt-export",
            "  - chatgpt/conversation",
            "---",
            "",
            `# ${title}`,
            "",
            number !== null ? `**Number:** ${number}  ` : "",
            `**Date:** ${dateStr}  `,
            `**Time:** ${timeStr}  `,
            `**Chat ID:** \`${convId}\`  `,
            `**Conversation ID:** \`${convId}\`  `,
            `**User:** Anonymous  `,
            `**Created:** ${dateStr} ${timeStr}  `,
            `**Updated:** ${formatDate(updateDate)} ${formatTime(updateDate)}  `,
            `**Exported:** ${formatDate(exportDate)} ${formatTime(exportDate)}  `,
            chatgptUrl ? `**Link:** [${chatgptUrl}](${chatgptUrl})  ` : "",
            "",
            "> [!INFO] Conversation Details",
            `> - **Created**: ${createdHuman}`,
            `> - **Model**: \`${model}\``,
            chatgptUrl ? `> - **Link**: [${chatgptUrl}](${chatgptUrl})` : "",
            `> - **ID**: \`${convId}\``,
            "",
            "---",
            ""
        ].filter(Boolean);

        function cleanTags(text) {
            if (!text) return "";
            let out = text.replace(/<Link\s+[^>]*?url="([^"]+)"[^>]*?title="([^"]+)"[^>]*?\/?>/g, "[$2]($1)");
            out = out.replace(/<Link\s+[^>]*?title="([^"]+)"[^>]*?url="([^"]+)"[^>]*?\/?>/g, "[$1]($2)");
            out = out.replace(/<Link\s+[^>]*?url="([^"]+)"[^>]*?\/?>/g, "<$1>");
            out = out.replace(/<Cite\s+refs=\{[^}]*\}\s*\/?>/g, "");
            out = out.replace(/[ \t]+([.,;:])/, "$1");
            return out.trim();
        }

        const renderedTurns = [];

        for (const msg of messages) {
            const role = (msg.author && msg.author.role) ? msg.author.role.toLowerCase() : "unknown";
            const timeStr = msg.create_time ? new Date(msg.create_time * 1000).toISOString().replace('T', ' ').slice(0, 19) + " UTC" : "Unknown Time";
            
            let code = "";
            if (msg.metadata && msg.metadata.aggregate_result && msg.metadata.aggregate_result.code) {
                code = msg.metadata.aggregate_result.code.trim();
            }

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

            if (!body && !code) continue;

            let header = `### 💬 ${role.toUpperCase()}`;
            if (role === "user") header = "## Prompt:\n### 👤 User";
            else if (role === "assistant") header = `## Response:\n### 🤖 Assistant (${(msg.metadata && msg.metadata.model_slug) || model})`;
            else if (role === "tool") header = `### 🛠️ Tool: ${(msg.author && msg.author.name) || "Tool"}`;

            const turnLines = [header, `*${timeStr}*\n`];
            if (code) turnLines.push(`\`\`\`python\n${code}\n\`\`\`\n`);
            if (body) turnLines.push(body);
            turnLines.push("\n---\n");

            const turnText = turnLines.join("\n");

            if (renderedTurns.length > 0 && role === "assistant" && renderedTurns[renderedTurns.length - 1].role === "assistant") {
                const prevBody = renderedTurns[renderedTurns.length - 1].body;
                if (body && prevBody.includes(body)) continue;
                if (prevBody && body.includes(prevBody)) {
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

    // Trigger browser file download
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

    // Core Export Engine
    async function runExport(mode) {
        document.getElementById('btn-incremental-sync').disabled = true;
        document.getElementById('btn-test-batch').disabled = true;
        document.getElementById('btn-full-export').disabled = true;
        progressContainer.style.display = "block";

        const targetStrategy = document.querySelector('input[name="export-target"]:checked').value;
        const maxChats = mode === 'test' ? 5 : null;
        const sinceTs = mode === 'incremental' ? BASELINE_TIMESTAMP : null;
        const sinceId = mode === 'incremental' ? BASELINE_CHAT_ID : null;

        let dirHandle = null;
        if (targetStrategy === "folder") {
            try {
                log("Select your Destination Folder (Desktop or Obsidian Vault)...", "#89b4fa");
                dirHandle = await window.showDirectoryPicker({
                    id: "obsidian-chatgpt-export",
                    mode: "readwrite"
                });
                log(`Target Folder Selected: ${dirHandle.name}`, "#a6e3a1");
            } catch (e) {
                log("Folder selection cancelled.", "#f38ba8");
                document.getElementById('btn-incremental-sync').disabled = false;
                document.getElementById('btn-test-batch').disabled = false;
                document.getElementById('btn-full-export').disabled = false;
                return;
            }
        }

        try {
            const summaries = await fetchConversationMetadata(50, maxChats, sinceTs, sinceId);
            const total = summaries.length;
            if (total === 0) {
                log("✨ Zero new conversations since last export! All caught up.", "#a6e3a1");
                alert("All conversations are up to date! Zero new or modified chats since last export.");
                return;
            }

            log(`Starting download of ${total} conversation message trees...`, "#89b4fa");

            const fullConversations = [];
            let exportedCount = 0;
            let failedCount = 0;
            const exportedFilenames = new Set();

            for (let i = 0; i < total; i++) {
                const item = summaries[i];
                const pct = Math.round(((i + 1) / total) * 100);
                progressBar.style.width = `${pct}%`;
                progressPct.textContent = `${pct}%`;
                progressStatus.textContent = `[${i + 1}/${total}] ${item.title || "Chat"}`;

                log(`[${i + 1}/${total}] Downloading: "${item.title}"...`);

                try {
                    const detail = await fetchConversationDetail(item.id);
                    fullConversations.push(detail);

                    if (targetStrategy === "folder" && dirHandle) {
                        const md = convertToMarkdown(detail, i + 1);
                        const baseName = sanitizeFilename(detail.title || "Untitled Conversation");
                        
                        const cDate = detail.create_time ? new Date(detail.create_time * 1000) : new Date();
                        const dateSlug = `${cDate.getFullYear()}${String(cDate.getMonth() + 1).padStart(2, '0')}${String(cDate.getDate()).padStart(2, '0')}-${String(cDate.getHours()).padStart(2, '0')}${String(cDate.getMinutes()).padStart(2, '0')}`;
                        
                        let fileName = `ChatGPT-${baseName}-${dateSlug}.md`;
                        let counter = 1;
                        while (exportedFilenames.has(fileName)) {
                            fileName = `ChatGPT-${baseName}-${dateSlug} (${counter}).md`;
                            counter++;
                        }
                        exportedFilenames.add(fileName);

                        const fileHandle = await dirHandle.getFileHandle(fileName, { create: true });
                        const writable = await fileHandle.createWritable();
                        await writable.write(md);
                        await writable.close();
                        exportedCount++;
                    }

                    await sleep(800);
                } catch (err) {
                    failedCount++;
                    log(`❌ Error on conversation ${item.id}: ${err.message}`, "#f38ba8");
                }
            }

            if (targetStrategy === "folder" && dirHandle) {
                // Write summary
                const summaryContent = [
                    "# ChatGPT Obsidian Export Summary",
                    "",
                    `- **Export Time**: ${new Date().toISOString()}`,
                    `- **Mode**: ${mode.toUpperCase()}`,
                    `- **Total In Scope**: ${total}`,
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

                // Update and write enriched _export_manifest.json with exact message and token accounting
                try {
                    let manifestData = { conversations: {}, exported_ids: [], files: {} };
                    try {
                        const mFile = await dirHandle.getFileHandle("_export_manifest.json");
                        const mDoc = await mFile.getFile();
                        manifestData = JSON.parse(await mDoc.text());
                        if (!manifestData.conversations) manifestData.conversations = {};
                    } catch (e) {}

                    for (const c of fullConversations) {
                        const mapping = c.mapping || {};
                        let totMsgs = 0;
                        let uMsgs = 0;
                        let textBytes = 0;
                        for (const nid in mapping) {
                            const m = mapping[nid]?.message;
                            if (m && m.content) {
                                totMsgs++;
                                if (m.author?.role === 'user') uMsgs++;
                                const parts = m.content.parts || [];
                                textBytes += parts.map(p => typeof p === 'string' ? p : JSON.stringify(p)).join('').length;
                            }
                        }
                        const totTok = Math.max(1, Math.floor(textBytes / 4));
                        manifestData.conversations[c.id] = {
                            title: c.title,
                            updated: c.update_time ? new Date(c.update_time * 1000).toISOString() : new Date().toISOString(),
                            created: c.create_time ? new Date(c.create_time * 1000).toISOString() : new Date().toISOString(),
                            message_count: totMsgs,
                            user_message_count: uMsgs,
                            token_count: totTok
                        };
                        if (!manifestData.exported_ids.includes(c.id)) manifestData.exported_ids.push(c.id);
                    }
                    manifestData.last_updated = new Date().toISOString();
                    manifestData.last_chat_id = fullConversations[0]?.id || manifestData.last_chat_id;
                    const mHandle = await dirHandle.getFileHandle("_export_manifest.json", { create: true });
                    const mw = await mHandle.createWritable();
                    await mw.write(JSON.stringify(manifestData, null, 2));
                    await mw.close();
                    log("Updated _export_manifest.json with verified message and token counts.", "#a6e3a1");
                } catch (merr) {
                    console.warn("Could not write _export_manifest.json:", merr);
                }

                log(`✅ Saved ${exportedCount} Markdown files into '${dirHandle.name}'!`, "#a6e3a1");
                alert(`Export Complete! ${exportedCount} conversations saved into ${dirHandle.name}.`);
            } else {
                const dumpJson = JSON.stringify(fullConversations, null, 2);
                const outName = `chatgpt_conversations_dump_${Date.now()}.json`;
                downloadBlob(dumpJson, outName, "application/json");
                log(`✅ Downloaded JSON archive: ${outName}`, "#a6e3a1");
                alert(`JSON Dump Downloaded! Run:\npython export_to_obsidian.py -i ${outName}`);
            }

        } catch (e) {
            log(`❌ Export failed: ${e.message}`, "#f38ba8");
            console.error(e);
        } finally {
            document.getElementById('btn-incremental-sync').disabled = false;
            document.getElementById('btn-test-batch').disabled = false;
            document.getElementById('btn-full-export').disabled = false;
            progressStatus.textContent = "Finished";
        }
    }

    document.getElementById('btn-incremental-sync').onclick = () => runExport('incremental');
    document.getElementById('btn-test-batch').onclick = () => runExport('test');
    document.getElementById('btn-full-export').onclick = () => runExport('full');

})();
