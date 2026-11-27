#!/usr/bin/env python3
"""
ChatGPT to Obsidian Markdown Exporter & Web Downloader
======================================================
A Windows-compatible, local, privacy-first exporter that:
1. Identifies the most recent export timestamp or chat ID from the last successful run
   (via manifest inspection or fallback scan of vault/desktop markdown files).
2. Connects to ChatGPT web application (/backend-api) or offline JSON/ZIP exports
   and incrementally filters down to only chats created or updated after that high-water mark.
3. Preserves existing functionality saving each new chat separately on the Desktop,
   including: Number, Date, Time, Chat ID, Conversation ID, Title, User Input, and AI Response.
4. Uploads/mirrors the entire collection to the Obsidian vault with rich YAML frontmatter,
   Dataview compatibility, and updates the Master Index and Dataview Dashboard.
5. Runs 100% locally with zero external third-party dependencies (pure standard library).
"""

import os
import sys
import json
import re
import time
import zipfile
import argparse
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple, Set


# Ensure UTF-8 output on Windows consoles
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# Default paths on Windows
DEFAULT_DESKTOP_DIR = Path.home() / "Desktop"
DEFAULT_VAULT_DIR = Path.home() / "Documents" / "Personal Memory Vault" / "09 - ChatGPT Conversations"

# Windows invalid path characters and reserved names
INVALID_WIN_CHARS_PATTERN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_WIN_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"
}


def sanitize_filename(name: str, max_length: int = 80) -> str:
    """
    Sanitize a string for use as a Windows file name.
    Strips invalid characters, normalizes whitespace, trims length,
    and guards against reserved Windows device names.
    """
    if not name or not name.strip():
        return "Untitled Conversation"
    
    clean_name = INVALID_WIN_CHARS_PATTERN.sub("-", name)
    clean_name = re.sub(r'-+', '-', clean_name)
    clean_name = re.sub(r'\s+', ' ', clean_name).strip()
    clean_name = clean_name.strip('. -')
    
    stem = clean_name.split('.')[0].upper()
    if stem in RESERVED_WIN_NAMES:
        clean_name = f"_{clean_name}"
        
    if not clean_name:
        clean_name = "Untitled"
        
    if len(clean_name) > max_length:
        clean_name = clean_name[:max_length].rstrip('. -')
        
    return clean_name


def parse_timestamp(val: Any) -> Optional[float]:
    """Parse a timestamp (float, int, or string ISO/date) to Unix epoch float."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        val = val.strip()
        if not val:
            return None
        try:
            return float(val)
        except ValueError:
            pass
        
        # Try various date formats
        cleaned_val = val.replace("Z", "+00:00")
        for fmt in (
            "%Y-%m-%dT%H:%M:%S.%f%z",
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%S.%f",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d %H:%M:%S",
            "%m/%d/%Y %H:%M:%S",
            "%m/%d/%Y %H:%M",
            "%Y-%m-%d",
        ):
            try:
                dt = datetime.strptime(cleaned_val.split("+")[0], fmt)
                return dt.timestamp()
            except ValueError:
                continue
    return None


def format_iso_timestamp(ts: Optional[float]) -> str:
    """Convert a unix timestamp to ISO 8601 string, or return current time."""
    if not ts:
        return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        dt = datetime.utcfromtimestamp(ts)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def format_human_timestamp(ts: Optional[float]) -> str:
    """Convert a unix timestamp to human-readable string."""
    if not ts:
        return "Unknown Date"
    try:
        dt = datetime.utcfromtimestamp(ts)
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        return "Unknown Date"


def format_date_time_components(ts: Optional[float]) -> Dict[str, str]:
    """Extract individual date, time, slug, and human strings from a timestamp."""
    if not ts:
        now_dt = datetime.utcnow()
        return {
            "date": now_dt.strftime("%m/%d/%Y"),
            "time": now_dt.strftime("%H:%M:%S"),
            "slug": now_dt.strftime("%Y%m%d-%H%M"),
            "human": now_dt.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "iso": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        }
    try:
        dt = datetime.utcfromtimestamp(ts)
        return {
            "date": dt.strftime("%m/%d/%Y"),
            "time": dt.strftime("%H:%M:%S"),
            "slug": dt.strftime("%Y%m%d-%H%M"),
            "human": dt.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "iso": dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        }
    except Exception:
        now_dt = datetime.utcnow()
        return {
            "date": now_dt.strftime("%m/%d/%Y"),
            "time": now_dt.strftime("%H:%M:%S"),
            "slug": now_dt.strftime("%Y%m%d-%H%M"),
            "human": now_dt.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "iso": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        }


def clean_internal_tags(text: str) -> str:
    """Convert ChatGPT internal search/browsing tags into clean Markdown."""
    if not text:
        return ""
    
    text = re.sub(
        r'<Link\s+[^>]*?url="([^"]+)"[^>]*?title="([^"]+)"[^>]*?\/?>',
        r'[\2](\1)',
        text
    )
    text = re.sub(
        r'<Link\s+[^>]*?title="([^"]+)"[^>]*?url="([^"]+)"[^>]*?\/?>',
        r'[\1](\2)',
        text
    )
    text = re.sub(
        r'<Link\s+[^>]*?url="([^"]+)"[^>]*?\/?>',
        r'<\1>',
        text
    )
    text = re.sub(r'<Cite\s+refs=\{[^}]*\}\s*\/?>', '', text)
    text = re.sub(r'[ \t]+([.,;:])', r'\1', text)
    return text.strip()


def extract_message_text(content: Any) -> str:
    """Extract plain text or structured elements from a ChatGPT message content object."""
    if not content:
        return ""
    
    if isinstance(content, str):
        return clean_internal_tags(content)
    
    if not isinstance(content, dict):
        return clean_internal_tags(str(content))
    
    content_type = content.get("content_type", "text")
    parts = content.get("parts", [])
    
    formatted_parts: List[str] = []
    
    for part in parts:
        if isinstance(part, str):
            formatted_parts.append(part)
        elif isinstance(part, dict):
            part_type = part.get("content_type", "")
            if part_type == "image_asset_pointer":
                asset_id = part.get("asset_pointer", "unknown_asset")
                formatted_parts.append(f"\n> 🖼️ *[Attached Image: `{asset_id}`]*\n")
            elif "text" in part:
                formatted_parts.append(part["text"])
            else:
                formatted_parts.append(json.dumps(part, indent=2))
        else:
            formatted_parts.append(str(part))
            
    raw_text = "".join(formatted_parts).strip()
    
    if content_type == "execution_output":
        return f"\n```\n{raw_text}\n```\n"
    elif content_type == "code":
        lang = content.get("language", "python")
        code_text = content.get("text", raw_text)
        return f"\n```{lang}\n{code_text.strip()}\n```\n"
    
    return clean_internal_tags(raw_text)


def traverse_conversation_tree(mapping: Dict[str, Any], current_node_id: Optional[str]) -> List[Dict[str, Any]]:
    """
    Traverse the conversation mapping DAG.
    Starts at current_node_id and follows parent pointers up to root,
    then reverses the chain to get the exact chronological active thread.
    """
    if not mapping:
        return []
    
    if current_node_id and current_node_id in mapping:
        active_chain: List[Dict[str, Any]] = []
        curr = current_node_id
        visited = set()
        
        while curr and curr in mapping and curr not in visited:
            visited.add(curr)
            node = mapping[curr]
            if node.get("message"):
                active_chain.append(node["message"])
            curr = node.get("parent")
            
        active_chain.reverse()
        return active_chain
    
    root_nodes = [nid for nid, node in mapping.items() if not node.get("parent")]
    messages: List[Dict[str, Any]] = []
    visited = set()
    
    def dfs(nid: str):
        if nid in visited or nid not in mapping:
            return
        visited.add(nid)
        node = mapping[nid]
        if node.get("message"):
            messages.append(node["message"])
        for child_id in node.get("children", []):
            dfs(child_id)
            
    for root in root_nodes:
        dfs(root)
        
    return messages


def identify_last_successful_run(
    manifest_paths: Optional[List[Path]] = None,
    vault_dir: Optional[Path] = None,
    desktop_dir: Optional[Path] = None
) -> Tuple[Optional[float], Optional[str], Set[str], Dict[str, Any]]:
    """
    Identify the most recent export timestamp and chat ID from the last successful run.
    1. Inspects _export_manifest.json in candidate locations.
    2. Fallback: Scans existing markdown files in vault_dir and desktop_dir for frontmatter/body markers.
    Returns:
        (latest_timestamp, latest_chat_id, set_of_exported_ids, merged_manifest)
    """
    candidates = list(manifest_paths or [])
    if vault_dir:
        candidates.append(vault_dir / "_export_manifest.json")
    if desktop_dir:
        candidates.append(desktop_dir / "_export_manifest.json")
    candidates.append(Path("_export_manifest.json"))
    
    merged_manifest: Dict[str, Any] = {
        "exported_ids": [],
        "files": {},
        "files_reverse": {},
        "conversations": {},
        "last_export_timestamp": None,
        "last_chat_id": None
    }
    
    exported_ids: Set[str] = set()
    latest_ts: Optional[float] = None
    latest_id: Optional[str] = None
    
    # Phase 1: Load and merge candidate manifests
    for mpath in candidates:
        if mpath.exists():
            try:
                with open(mpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    
                for cid in data.get("exported_ids", []):
                    exported_ids.add(cid)
                    
                for cid, fname in data.get("files", {}).items():
                    merged_manifest["files"][cid] = fname
                    merged_manifest["files_reverse"][fname] = cid
                    
                conv_map = data.get("conversations", {})
                for cid, cinfo in conv_map.items():
                    merged_manifest["conversations"][cid] = cinfo
                    c_ts = parse_timestamp(cinfo.get("updated") or cinfo.get("created"))
                    if c_ts and (latest_ts is None or c_ts > latest_ts):
                        latest_ts = c_ts
                        latest_id = cid
                        
                manifest_ts = parse_timestamp(data.get("last_export_timestamp"))
                if manifest_ts and (latest_ts is None or manifest_ts > latest_ts):
                    latest_ts = manifest_ts
                    latest_id = data.get("last_chat_id") or latest_id
            except Exception:
                continue
                
    # Phase 2: Fallback scan of existing Markdown files if manifest is sparse
    scan_dirs = []
    if vault_dir and vault_dir.exists():
        scan_dirs.append(vault_dir)
        # If vault_dir is a subfolder, also check parent vault root
        if vault_dir.parent and vault_dir.parent.exists() and "vault" in vault_dir.parent.name.lower():
            scan_dirs.append(vault_dir.parent)
    if desktop_dir and desktop_dir.exists():
        scan_dirs.append(desktop_dir)
        
    for sdir in scan_dirs:
        try:
            # Use rglob if parent vault or desktop root, glob if specific export folder
            is_deep = sdir == desktop_dir or (vault_dir and sdir == vault_dir.parent)
            md_generator = sdir.rglob("*.md") if is_deep else sdir.glob("*.md")
            
            for md_file in md_generator:
                if md_file.name.startswith("_") or md_file.name in ("ChatGPT Master Index.md", "ChatGPT Dashboard.md"):
                    continue
                try:
                    with open(md_file, "r", encoding="utf-8", errors="replace") as f:
                        header = "".join([f.readline() for _ in range(40)])
                        
                    # Extract conversation ID
                    cid_match = re.search(r'(?:conversation_id|chat_id):\s*["\']?([a-zA-Z0-9_\-]+)["\']?', header, re.IGNORECASE)
                    if not cid_match:
                        cid_match = re.search(r'chatgpt\.com/c/([a-zA-Z0-9_\-]+)', header, re.IGNORECASE)
                    cid = cid_match.group(1) if cid_match else None
                    
                    if not cid and "chatgpt" not in header.lower() and not md_file.name.startswith("ChatGPT"):
                        continue
                        
                    if cid:
                        exported_ids.add(cid)
                        
                    # Extract timestamp from frontmatter or body
                    file_ts = None
                    ts_match = re.search(r'\nupdated:\s*["\']?([0-9T:\-\.Z\s]+)["\']?', header, re.IGNORECASE)
                    if ts_match:
                        file_ts = parse_timestamp(ts_match.group(1))
                        
                    if not file_ts:
                        body_ts_match = re.search(r'\*\*(?:Updated|Created):\*\*\s*([0-9/\s:]+)', header)
                        if body_ts_match:
                            file_ts = parse_timestamp(body_ts_match.group(1))
                            
                    if not file_ts:
                        ts_match_cr = re.search(r'\ncreated:\s*["\']?([0-9T:\-\.Z\s]+)["\']?', header, re.IGNORECASE)
                        if ts_match_cr:
                            file_ts = parse_timestamp(ts_match_cr.group(1))
                            
                    # Try filename timestamp slug (e.g., ChatGPT-...-20261029-1618.md)
                    if not file_ts:
                        slug_match = re.search(r'-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})\.md$', md_file.name)
                        if slug_match:
                            try:
                                dt = datetime(
                                    int(slug_match.group(1)), int(slug_match.group(2)), int(slug_match.group(3)),
                                    int(slug_match.group(4)), int(slug_match.group(5))
                                )
                                file_ts = dt.timestamp()
                            except Exception:
                                pass
                                
                    if file_ts and file_ts > 1000000000:
                        if latest_ts is None or file_ts > latest_ts:
                            latest_ts = file_ts
                            if cid:
                                latest_id = cid
                except Exception:
                    continue
        except Exception:
            pass

    merged_manifest["exported_ids"] = list(exported_ids)
    merged_manifest["last_export_timestamp"] = latest_ts
    merged_manifest["last_chat_id"] = latest_id
    
    return latest_ts, latest_id, exported_ids, merged_manifest


def filter_conversations_since(
    conversations: List[Dict[str, Any]],
    since_timestamp: Optional[float] = None,
    since_id: Optional[str] = None,
    exported_ids: Optional[Set[str]] = None,
    manifest: Optional[Dict[str, Any]] = None
) -> List[Dict[str, Any]]:
    """
    Filter conversations with cross-checking against manifest:
    - Never skip if live message count > manifest message count.
    - Never skip if live user message count > manifest user message count.
    - Never skip if live update timestamp > manifest update timestamp.
    - Prevents data loss for ongoing multi-turn conversations.
    """
    if since_timestamp is None and since_id is None and not exported_ids and not manifest:
        return conversations
        
    filtered: List[Dict[str, Any]] = []
    manifest_convs = (manifest.get("conversations") or {}) if manifest else {}
    
    for conv in conversations:
        cid = conv.get("id") or conv.get("conversation_id")
        c_ts = parse_timestamp(conv.get("update_time") or conv.get("create_time"))
        
        # Calculate live message and user turn counts if tree mapping is available
        mapping = conv.get("mapping") or {}
        live_msg_count = 0
        live_user_msg_count = 0
        if mapping:
            for node in mapping.values():
                msg = node.get("message")
                if msg and msg.get("content"):
                    live_msg_count += 1
                    if msg.get("author", {}).get("role") == "user":
                        live_user_msg_count += 1
                        
        manifest_record = manifest_convs.get(cid)
        if manifest_record:
            prev_msg_count = manifest_record.get("message_count") or manifest_record.get("total_messages", 0)
            prev_user_count = manifest_record.get("user_message_count", 0)
            prev_ts = parse_timestamp(manifest_record.get("updated") or manifest_record.get("update_time") or manifest_record.get("created"))
            
            # Cross-check: If ongoing conversation has new messages or turns, re-export it!
            if live_msg_count > prev_msg_count or live_user_msg_count > prev_user_count:
                filtered.append(conv)
                continue
                
            if c_ts is not None and prev_ts is not None and c_ts > prev_ts:
                filtered.append(conv)
                continue
                
            # If matching exactly and no new messages, skip
            continue
            
        # If conversation is brand new (not in manifest), export it
        if exported_ids and cid in exported_ids:
            if c_ts is not None and since_timestamp is not None and c_ts > since_timestamp:
                filtered.append(conv)
            continue
            
        filtered.append(conv)
        
    return filtered


def conversation_to_markdown(
    conv: Dict[str, Any],
    number: Optional[int] = None
) -> Tuple[str, Dict[str, Any]]:
    """
    Convert a ChatGPT conversation dictionary into Obsidian and Desktop compatible Markdown.
    Includes: number, date, time, chat ID, conversation ID, title, user input, and AI response.
    """
    title = conv.get("title") or "Untitled Conversation"
    conv_id = conv.get("id") or conv.get("conversation_id") or "unknown_id"
    create_time = parse_timestamp(conv.get("create_time"))
    update_time = parse_timestamp(conv.get("update_time")) or create_time
    
    dt_created = format_date_time_components(create_time)
    dt_updated = format_date_time_components(update_time)
    dt_exported = format_date_time_components(time.time())
    
    mapping = conv.get("mapping") or {}
    current_node = conv.get("current_node")
    messages = traverse_conversation_tree(mapping, current_node)
    
    # Detect primary model
    model_name = "unknown"
    for msg in messages:
        author = msg.get("author", {})
        metadata = msg.get("metadata", {})
        if author.get("role") == "assistant":
            model_name = metadata.get("model_slug") or metadata.get("model") or model_name
            if model_name != "unknown":
                break
                
    safe_yaml_title = title.replace('\r', ' ').replace('\n', ' ').replace('"', '\\"').strip()
    chatgpt_url = f"https://chatgpt.com/c/{conv_id}" if conv_id and conv_id != "unknown_id" else ""
    
    # Structured Frontmatter
    lines = [
        "---",
        f'title: "{safe_yaml_title}"'
    ]
    if number is not None:
        lines.append(f'number: {number}')
    lines.extend([
        f'date: "{dt_created["date"]}"',
        f'time: "{dt_created["time"]}"',
        f'chat_id: "{conv_id}"',
        f'conversation_id: "{conv_id}"',
        f'url: "{chatgpt_url}"',
        f'created: {dt_created["iso"]}',
        f'updated: {dt_updated["iso"]}',
        f'model: "{model_name}"',
        "tags:",
        "  - chatgpt-export",
        "  - chatgpt/conversation",
        "---",
        "",
        f"# {title}",
        ""
    ])
    
    # Metadata Block (Preserving Desktop format specifications)
    meta_block = []
    if number is not None:
        meta_block.append(f"**Number:** {number}  ")
    meta_block.extend([
        f"**Date:** {dt_created['date']}  ",
        f"**Time:** {dt_created['time']}  ",
        f"**Chat ID:** `{conv_id}`  ",
        f"**Conversation ID:** `{conv_id}`  ",
        "**User:** Anonymous  ",
        f"**Created:** {dt_created['date']} {dt_created['time']}  ",
        f"**Updated:** {dt_updated['date']} {dt_updated['time']}  ",
        f"**Exported:** {dt_exported['date']} {dt_exported['time']}  ",
        f"**Link:** [{chatgpt_url}]({chatgpt_url})  " if chatgpt_url else "",
        "",
        "> [!INFO] Conversation Details",
        f"> - **Created**: {dt_created['human']}",
        f"> - **Model**: `{model_name}`",
        f"> - **Link**: [{chatgpt_url}]({chatgpt_url})" if chatgpt_url else "",
        f"> - **ID**: `{conv_id}`",
        "",
        "---",
        ""
    ])
    lines.extend([b for b in meta_block if b != ""])
    
    # Process Conversation Turns
    rendered_turns = []
    for msg in messages:
        author = msg.get("author", {})
        role = author.get("role", "unknown").lower()
        msg_time = parse_timestamp(msg.get("create_time"))
        human_msg_time = format_human_timestamp(msg_time)
        content_obj = msg.get("content", {})
        body = extract_message_text(content_obj)
        
        metadata = msg.get("metadata", {})
        code = ""
        if "aggregate_result" in metadata:
            code = metadata["aggregate_result"].get("code", "")
            
        if not body and not code:
            continue
            
        # Role Header preserving User Input and AI Response structures
        if role == "user":
            header = "## Prompt:\n### 👤 User"
        elif role == "assistant":
            author_model = msg.get("metadata", {}).get("model_slug") or model_name
            header = f"## Response:\n### 🤖 Assistant ({author_model})"
        elif role == "tool":
            tool_name = author.get("name") or "Tool"
            header = f"### 🛠️ Tool: {tool_name}"
        else:
            header = f"### 💬 {role.capitalize()}"
            
        turn_lines = [header, f"*{human_msg_time}*\n"]
        if code:
            turn_lines.append(f"```python\n{code.strip()}\n```\n")
        if body:
            turn_lines.append(body)
        turn_lines.append("\n---\n")
        
        turn_text = "\n".join(turn_lines)
        
        # Deduplication check for streaming chunks
        if rendered_turns and role == "assistant" and rendered_turns[-1]["role"] == "assistant":
            prev_body = rendered_turns[-1]["body"]
            if body and body in prev_body:
                continue
            if prev_body and prev_body in body:
                rendered_turns[-1] = {"role": role, "body": body, "text": turn_text}
                continue
                
        rendered_turns.append({"role": role, "body": body, "text": turn_text})
        
    for turn in rendered_turns:
        lines.append(turn["text"])
        
    markdown_content = "\n".join(lines)
    user_msgs = sum(1 for t in rendered_turns if t.get("role") == "user")
    asst_msgs = sum(1 for t in rendered_turns if t.get("role") == "assistant")
    approx_tokens = max(1, len(markdown_content) // 4)
    meta = {
        "id": conv_id,
        "title": title,
        "number": number,
        "create_time": create_time,
        "update_time": update_time,
        "date": dt_created["date"],
        "time": dt_created["time"],
        "slug": dt_created["slug"],
        "message_count": len(rendered_turns),
        "user_message_count": user_msgs,
        "assistant_message_count": asst_msgs,
        "token_count": approx_tokens,
        "model": model_name
    }
    return markdown_content, meta


def fetch_incremental_conversations_from_web(
    token: str,
    since_timestamp: Optional[float] = None,
    since_id: Optional[str] = None,
    exported_ids: Optional[Set[str]] = None,
    max_items: Optional[int] = None,
    base_url: str = "https://chatgpt.com/backend-api"
) -> List[Dict[str, Any]]:
    """
    Connect to ChatGPT web application /backend-api, page through available conversations
    ordered by update time, stop when encountering the high-water mark, and download full details.
    """
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    
    conversations_to_fetch: List[Dict[str, Any]] = []
    offset = 0
    limit = 50
    has_more = True
    
    since_str = format_human_timestamp(since_timestamp) if since_timestamp else "Beginning of time"
    print(f"\n[Web Downloader] Filtering ChatGPT conversations updated after: {since_str}")
    if since_id:
        print(f"[Web Downloader] High-water Chat ID cutoff: {since_id}")
        
    while has_more:
        url = f"{base_url}/conversations?offset={offset}&limit={limit}&order=updated"
        req = urllib.request.Request(url, headers=headers)
        
        retries = 3
        data = None
        while retries > 0:
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8"))
                        break
            except urllib.error.HTTPError as he:
                if he.code == 429:
                    print(f"[Web Downloader] Rate limit reached. Pausing 5 seconds...", file=sys.stderr)
                    time.sleep(5)
                elif he.code in (401, 403):
                    raise PermissionError(f"Authentication failed (HTTP {he.code}). Bearer accessToken expired or invalid.")
                else:
                    retries -= 1
                    time.sleep(2)
            except Exception as e:
                retries -= 1
                time.sleep(2)
                if retries == 0:
                    raise RuntimeError(f"Network error querying conversation list: {e}")
                    
        if not data:
            break
            
        items = data.get("items", [])
        if not items:
            break
            
        halted = False
        for item in items:
            cid = item.get("id")
            c_ts = parse_timestamp(item.get("update_time") or item.get("create_time"))
            
            # Check if high-water mark reached
            if since_id and cid == since_id:
                print(f"[Web Downloader] Encountered high-water Chat ID '{cid}'. Stopping list pagination.")
                halted = True
                break
                
            if since_timestamp is not None and c_ts is not None:
                if c_ts <= since_timestamp:
                    print(f"[Web Downloader] Encountered conversation timestamp ({format_human_timestamp(c_ts)}) <= high-water mark. Stopping list pagination.")
                    halted = True
                    break
                    
            if exported_ids and cid in exported_ids and (since_timestamp and c_ts and c_ts <= since_timestamp):
                continue
                
            conversations_to_fetch.append(item)
            if max_items and len(conversations_to_fetch) >= max_items:
                halted = True
                break
                
        if halted:
            break
            
        offset += limit
        if offset >= data.get("total", 0) or len(items) < limit:
            has_more = False
        else:
            time.sleep(0.5)
            
    print(f"[Web Downloader] Discovered {len(conversations_to_fetch)} new or updated conversation(s) to download.")
    
    # Download full conversation message trees
    detailed_conversations: List[Dict[str, Any]] = []
    for i, item in enumerate(conversations_to_fetch, start=1):
        cid = item.get("id")
        title = item.get("title", "Untitled")
        print(f"[{i}/{len(conversations_to_fetch)}] 📥 Downloading conversation detail: {title} ({cid})...")
        
        detail_url = f"{base_url}/conversation/{cid}"
        detail_req = urllib.request.Request(detail_url, headers=headers)
        
        retries = 3
        conv_data = None
        while retries > 0:
            try:
                with urllib.request.urlopen(detail_req, timeout=30) as resp:
                    if resp.status == 200:
                        conv_data = json.loads(resp.read().decode("utf-8"))
                        break
            except urllib.error.HTTPError as he:
                if he.code == 429:
                    time.sleep(4)
                retries -= 1
                time.sleep(1.5)
            except Exception:
                retries -= 1
                time.sleep(1.5)
                
        if conv_data:
            detailed_conversations.append(conv_data)
        else:
            print(f"⚠️ Failed to download full thread for: {title} ({cid})", file=sys.stderr)
            
        time.sleep(0.6)  # polite pause
        
    return detailed_conversations


def load_conversations_from_source(input_path: Path) -> List[Dict[str, Any]]:
    """Load ChatGPT conversations from JSON dump or official export ZIP."""
    if not input_path.exists():
        raise FileNotFoundError(f"Source file not found: {input_path}")
        
    if input_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(input_path, 'r') as zf:
            for fname in zf.namelist():
                if fname.endswith("conversations.json"):
                    with zf.open(fname) as f:
                        return json.load(f)
            raise ValueError(f"No 'conversations.json' found inside {input_path.name}")
            
    with open(input_path, "r", encoding="utf-8") as f:
        data = json.load(f)
        
    if isinstance(data, list):
        return data
    elif isinstance(data, dict):
        if "conversations" in data and isinstance(data["conversations"], list):
            return data["conversations"]
        elif "items" in data and isinstance(data["items"], list):
            return data["items"]
        return [data]
        
    raise ValueError(f"Unrecognized data format in {input_path}")


def export_conversations(
    conversations: List[Dict[str, Any]],
    output_dir: Path,
    desktop_dir: Optional[Path] = None,
    vault_dir: Optional[Path] = None,
    test_mode: bool = False,
    max_test_count: int = 5,
    force_overwrite: bool = False,
    create_backup: bool = True,
    start_number: int = 1
) -> Dict[str, Any]:
    """
    Export list of conversations to Desktop and Obsidian Vault Markdown files.
    Preserves exact individual note structure on desktop and uploads full collection to vault.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    if desktop_dir:
        desktop_dir.mkdir(parents=True, exist_ok=True)
    if vault_dir:
        vault_dir.mkdir(parents=True, exist_ok=True)
        
    manifest_path = output_dir / "_export_manifest.json"
    manifest: Dict[str, Any] = {}
    if manifest_path.exists():
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
        except Exception:
            manifest = {}
            
    exported_ids = set(manifest.get("exported_ids", []))
    used_filenames = set(manifest.get("files", {}).values())
    
    targets = conversations[:max_test_count] if test_mode else conversations
    
    stats = {
        "total_input": len(conversations),
        "target_count": len(targets),
        "exported": 0,
        "skipped": 0,
        "failed": 0,
        "files_created": [],
        "errors": []
    }
    
    print(f"\n--- Starting Export ({'TEST MODE: First ' + str(len(targets)) if test_mode else 'FULL EXPORT: ' + str(len(targets))} conversations) ---")
    print(f"Primary Output: {output_dir.resolve()}")
    if desktop_dir:
        print(f"Desktop Target: {desktop_dir.resolve()}")
    if vault_dir:
        print(f"Obsidian Vault: {vault_dir.resolve()}\n")
        
    max_observed_ts = parse_timestamp(manifest.get("last_export_timestamp"))
    latest_conv_id = manifest.get("last_chat_id")
    
    for i, conv in enumerate(targets, start=start_number):
        conv_id = conv.get("id") or conv.get("conversation_id") or f"conv_{i}"
        title = conv.get("title") or "Untitled Conversation"
        
        if conv_id in exported_ids and not force_overwrite:
            stats["skipped"] += 1
            print(f"[{i}/{len(targets)}] ⏩ Skipped (already exported): {title}")
            continue
            
        try:
            md_content, meta = conversation_to_markdown(conv, number=i)
            
            # Update high-water markers
            c_ts = meta.get("update_time") or meta.get("create_time")
            if c_ts and (max_observed_ts is None or c_ts > max_observed_ts):
                max_observed_ts = c_ts
                latest_conv_id = conv_id
                
            base_filename = sanitize_filename(title)
            filename = f"{base_filename}.md"
            counter = 1
            
            # Destination path resolution
            dest_file = output_dir / filename
            while (dest_file.exists() and not force_overwrite) or (filename in used_filenames and conv_id != manifest.get("files_reverse", {}).get(filename)):
                filename = f"{base_filename} ({counter}).md"
                dest_file = output_dir / filename
                counter += 1
                
            if dest_file.exists() and force_overwrite and create_backup:
                bak_file = output_dir / f"{dest_file.stem}_{datetime.now().strftime('%Y%m%d%H%M%S')}.bak"
                dest_file.rename(bak_file)
                
            # Traversal security check
            resolved_dest = dest_file.resolve()
            resolved_out = output_dir.resolve()
            if not (resolved_dest == resolved_out or resolved_out in resolved_dest.parents):
                raise ValueError(f"Security: Target path '{dest_file}' attempts directory traversal.")

            # 1. Write to Primary Output
            with open(dest_file, "w", encoding="utf-8") as f:
                f.write(md_content)
                
            # 2. Write separately to Desktop (with standardized naming)
            if desktop_dir and desktop_dir != output_dir:
                date_slug = meta.get("slug") or datetime.utcnow().strftime("%Y%m%d-%H%M")
                desktop_filename = f"ChatGPT-{base_filename}-{date_slug}.md"
                desktop_dest = desktop_dir / desktop_filename
                with open(desktop_dest, "w", encoding="utf-8") as f:
                    f.write(md_content)
                    
            # 3. Mirror to Obsidian Vault Target
            if vault_dir and vault_dir != output_dir:
                vault_dest = vault_dir / filename
                with open(vault_dest, "w", encoding="utf-8") as f:
                    f.write(md_content)
                    
            stats["exported"] += 1
            stats["files_created"].append(dest_file.name)
            exported_ids.add(conv_id)
            used_filenames.add(dest_file.name)
            
            if "files" not in manifest:
                manifest["files"] = {}
            if "files_reverse" not in manifest:
                manifest["files_reverse"] = {}
            if "conversations" not in manifest:
                manifest["conversations"] = {}
                
            manifest["files"][conv_id] = dest_file.name
            manifest["files_reverse"][dest_file.name] = conv_id
            manifest["conversations"][conv_id] = {
                "title": title,
                "file": dest_file.name,
                "updated": meta.get("update_time"),
                "created": meta.get("create_time"),
                "message_count": meta.get("message_count", 0),
                "user_message_count": meta.get("user_message_count", 0),
                "assistant_message_count": meta.get("assistant_message_count", 0),
                "token_count": meta.get("token_count", 0),
                "exported": time.time()
            }
            
            print(f"[{i}/{len(targets)}] ✅ Exported: {dest_file.name} ({meta['message_count']} msgs)")
            
        except Exception as e:
            stats["failed"] += 1
            err_msg = f"Failed conversation '{title}' (ID: {conv_id}): {str(e)}"
            stats["errors"].append(err_msg)
            print(f"[{i}/{len(targets)}] ❌ Error: {err_msg}", file=sys.stderr)
            
    # Save Manifest in output_dir, vault_dir, and desktop_dir
    manifest["exported_ids"] = list(exported_ids)
    manifest["last_updated"] = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest["last_export_timestamp"] = max_observed_ts
    manifest["last_chat_id"] = latest_conv_id
    
    save_manifest_locations = [output_dir]
    if vault_dir and vault_dir != output_dir:
        save_manifest_locations.append(vault_dir)
    if desktop_dir and desktop_dir != output_dir:
        save_manifest_locations.append(desktop_dir)
        
    for s_loc in save_manifest_locations:
        try:
            with open(s_loc / "_export_manifest.json", "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2)
        except Exception:
            pass
            
    # Generate Summary Report
    summary_path = output_dir / "_export_summary.md"
    generate_summary_report(stats, summary_path, test_mode)
    
    # Generate / Update Obsidian Master Index & Dashboard
    target_vault = vault_dir or (output_dir if "vault" in str(output_dir).lower() else None)
    if target_vault:
        try:
            generate_dashboard_file(target_vault)
        except Exception as e:
            print(f"Notice: Dashboard generation skipped ({e})", file=sys.stderr)
            
    print("\n================== Export Summary ==================")
    print(f"Total Evaluated: {stats['target_count']}")
    print(f"Successfully Exported: {stats['exported']}")
    print(f"Skipped (Unchanged): {stats['skipped']}")
    print(f"Failures: {stats['failed']}")
    print(f"Summary Document: {summary_path.name}")
    print("====================================================\n")
    
    return stats


def generate_summary_report(stats: Dict[str, Any], summary_path: Path, test_mode: bool) -> None:
    """Write a markdown summary report of the export session."""
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    lines = [
        "# ChatGPT Obsidian Export Summary",
        "",
        f"- **Export Time**: {now_str}",
        f"- **Mode**: {'Test Batch' if test_mode else 'Full Export'}",
        f"- **Total In Scope**: {stats['target_count']}",
        f"- **Exported**: {stats['exported']}",
        f"- **Skipped (Already Exported)**: {stats['skipped']}",
        f"- **Failed**: {stats['failed']}",
        "",
        "## Files Exported This Session",
        ""
    ]
    
    if stats["files_created"]:
        for f in stats["files_created"]:
            lines.append(f"- [[{f.replace('.md', '')}]]")
    else:
        lines.append("*(No new files created)*")
        
    if stats["errors"]:
        lines.extend([
            "",
            "## Errors Encountered",
            ""
        ])
        for err in stats["errors"]:
            lines.append(f"- ⚠️ {err}")
            
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def generate_dashboard_file(vault_dir: Path) -> None:
    """Generate or update the interactive ChatGPT Dashboard.md in the Obsidian vault."""
    dashboard_path = vault_dir / "ChatGPT Dashboard.md"
    content = """---
title: "ChatGPT Dashboard"
type: dashboard
source: chatgpt-export
tags:
  - chatgpt/dashboard
  - dashboard
---

# 💬 ChatGPT Conversations Dashboard

> [!TIP] Interactive Dashboard
> Powered by Dataview. Automatically refreshed with newly exported conversations.

## 📊 Vault Overview

```dataview
TABLE length(rows) as "Total Conversations", min(rows.created) as "Earliest Chat", max(rows.updated) as "Latest Update"
FROM #chatgpt-export
WHERE file.name != "ChatGPT Dashboard" AND file.name != "ChatGPT Master Index"
GROUP BY true
```

## 🕒 Recent Conversations (Last 25)

```dataview
TABLE dateformat(date(created), "yyyy-MM-dd HH:mm") as "Created", model as "Model", word_count as "Words", file.link as "Conversation"
FROM #chatgpt-export
WHERE file.name != "ChatGPT Dashboard" AND file.name != "ChatGPT Master Index"
SORT updated desc
LIMIT 25
```

## 🤖 Conversations by AI Model

```dataview
TABLE length(rows) as "Total Chats"
FROM #chatgpt-export
WHERE file.name != "ChatGPT Dashboard" AND file.name != "ChatGPT Master Index"
GROUP BY model
SORT length(rows) desc
```

## 🏷️ Category & Subtag Distribution

```dataview
TABLE length(rows) as "Notes"
FROM #chatgpt-export
FLATTEN file.tags as Tag
WHERE Tag != "#chatgpt-export" AND Tag != "#chatgpt/conversation" AND file.name != "ChatGPT Dashboard"
GROUP BY Tag
SORT length(rows) desc
```
"""
    with open(dashboard_path, "w", encoding="utf-8") as f:
        f.write(content)


def main():
    parser = argparse.ArgumentParser(
        description="Download and export ChatGPT conversation history to Desktop and Obsidian."
    )
    parser.add_argument(
        "-i", "--input",
        type=str,
        help="Path to ChatGPT conversations JSON file or official export ZIP."
    )
    parser.add_argument(
        "-d", "--dest",
        type=str,
        help="Path to primary destination / Obsidian vault folder."
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="Connect to ChatGPT web application (/backend-api) directly to download latest chats."
    )
    parser.add_argument(
        "--token",
        type=str,
        help="Bearer accessToken for ChatGPT web application (or CHATGPT_ACCESS_TOKEN env var)."
    )
    parser.add_argument(
        "--desktop-dir",
        type=str,
        default=str(DEFAULT_DESKTOP_DIR),
        help=f"Desktop directory to save individual notes (default: {DEFAULT_DESKTOP_DIR})."
    )
    parser.add_argument(
        "--vault-dir",
        type=str,
        default=str(DEFAULT_VAULT_DIR),
        help=f"Obsidian Vault directory (default: {DEFAULT_VAULT_DIR})."
    )
    parser.add_argument(
        "--since-timestamp",
        type=float,
        help="Explicit Unix timestamp cutoff: only download/export conversations updated after this."
    )
    parser.add_argument(
        "--since-id",
        type=str,
        help="Explicit Chat ID cutoff: stop download when encountering this conversation."
    )
    parser.add_argument(
        "--force-full-scan",
        action="store_true",
        help="Ignore high-water mark and evaluate all conversations."
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="Test mode: Export only first 5 conversations for verification."
    )
    parser.add_argument(
        "--test-count",
        type=int,
        default=5,
        help="Number of conversations to export in test mode (default: 5)."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force re-export and overwrite existing files."
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="Do not create backup files when overwriting."
    )
    
    args = parser.parse_args()
    
    desktop_dir = Path(args.desktop_dir).expanduser().resolve()
    vault_dir = Path(args.dest or args.vault_dir).expanduser().resolve()
    primary_out = vault_dir if args.dest else desktop_dir
    
    # 1. Identify high-water mark from last successful run
    latest_ts, latest_id, exported_ids, manifest = identify_last_successful_run(
        manifest_paths=[primary_out / "_export_manifest.json"],
        vault_dir=vault_dir,
        desktop_dir=desktop_dir
    )
    
    if args.since_timestamp is not None:
        latest_ts = args.since_timestamp
    if args.since_id is not None:
        latest_id = args.since_id
        
    if args.force_full_scan:
        latest_ts = None
        latest_id = None
        print("[Incremental Sync] Force full scan enabled: ignoring previous high-water mark.")
    else:
        print("\n=== Incremental Sync State ===")
        print(f"Latest Recorded Export: {format_human_timestamp(latest_ts)} (ts: {latest_ts})")
        print(f"Latest Chat ID Cutoff: {latest_id or 'None'}")
        print(f"Known Exported Chats: {len(exported_ids)}")
        print("==============================\n")
        
    conversations: List[Dict[str, Any]] = []
    
    # 2. Acquire conversations: Web API or Offline file
    if args.web or (not args.input and not sys.stdin.isatty()):
        # Acquire Token
        token = args.token or os.environ.get("CHATGPT_ACCESS_TOKEN")
        if not token:
            token_file = Path(".token")
            if token_file.exists():
                token = token_file.read_text(encoding="utf-8").strip()
                
        if not token:
            print("=== ChatGPT Authentication Token Required ===")
            print("1. Open Chrome and log into https://chatgpt.com")
            print("2. Press F12 -> Console -> paste and run:")
            print("   (await (await fetch('/api/auth/session')).json()).accessToken")
            print("3. Paste the generated Bearer token below:")
            token = input("Bearer Token: ").strip().strip('"\'')
            
        if not token:
            print("Error: No authentication token provided. Exiting.", file=sys.stderr)
            sys.exit(1)
            
        conversations = fetch_incremental_conversations_from_web(
            token=token,
            since_timestamp=latest_ts,
            since_id=latest_id,
            exported_ids=exported_ids,
            max_items=args.test_count if args.test else None
        )
    else:
        input_str = args.input
        if not input_str:
            print("\n=== ChatGPT Exporter ===")
            print("Choose mode: specify -i <path_to_json_or_zip> or --web to fetch live.")
            input_str = input("Input File Path (or press Enter to cancel): ").strip().strip('"\'')
            
        if not input_str:
            print("Error: No input specified. Use --web or -i <file>. Exiting.")
            sys.exit(1)
            
        input_path = Path(input_str).expanduser().resolve()
        raw_convs = load_conversations_from_source(input_path)
        print(f"Loaded {len(raw_convs)} conversations from {input_path.name}")
        
        # Incremental filter with manifest cross-checking
        conversations = filter_conversations_since(
            conversations=raw_convs,
            since_timestamp=latest_ts,
            since_id=latest_id,
            exported_ids=exported_ids,
            manifest=manifest
        )
        print(f"Filtered down to {len(conversations)} conversation(s) created or updated after high-water mark.")
        
    if not conversations:
        print("\n✨ All conversations are up to date! Zero new or modified chats since last export.")
        sys.exit(0)
        
    export_conversations(
        conversations=conversations,
        output_dir=primary_out,
        desktop_dir=desktop_dir,
        vault_dir=vault_dir,
        test_mode=args.test,
        max_test_count=args.test_count,
        force_overwrite=args.force,
        create_backup=not args.no_backup,
        start_number=len(exported_ids) + 1
    )


if __name__ == "__main__":
    main()
