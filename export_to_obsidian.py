#!/usr/bin/env python3
"""
ChatGPT to Obsidian Markdown Exporter
=====================================
A Windows-compatible, local, privacy-first exporter that converts ChatGPT
conversation history (from official export ZIP/JSON or browser extraction dump)
into clean, beautifully structured Markdown files for Obsidian.

Key Features:
- Safe Windows file naming (strips illegal chars, prevents collisions & MAX_PATH issues).
- Full message tree traversal (preserves exact chronological order from active leaf node).
- Formats roles, models, timestamps, code blocks, tool executions, and web browsing quotes.
- Obsidian-friendly YAML frontmatter.
- Resumable (tracks exported conversations via _export_manifest.json).
- Never overwrites existing files without explicit flag or backup.
- Zero network exposure: runs 100% locally.
"""

import os
import sys
import json
import re
import zipfile
import argparse
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple


# Ensure UTF-8 output on Windows consoles
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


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
    
    # Replace illegal characters with a dash
    clean_name = INVALID_WIN_CHARS_PATTERN.sub("-", name)
    
    # Collapse multiple dashes and multiple spaces
    clean_name = re.sub(r'-+', '-', clean_name)
    clean_name = re.sub(r'\s+', ' ', clean_name).strip()
    clean_name = clean_name.strip('. -')  # Windows disallows trailing dots, spaces, or dangling dashes
    
    # Guard against reserved DOS/Windows names
    stem = clean_name.split('.')[0].upper()
    if stem in RESERVED_WIN_NAMES:
        clean_name = f"_{clean_name}"
        
    if not clean_name:
        clean_name = "Untitled"
        
    # Trim to maximum length while keeping words intact if possible
    if len(clean_name) > max_length:
        clean_name = clean_name[:max_length].rstrip('. -')
        
    return clean_name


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


def clean_internal_tags(text: str) -> str:
    """
    Convert ChatGPT internal search/browsing tags into clean Markdown.
    - <Link url="URL" title="TITLE"/> -> [TITLE](URL)
    - <Link title="TITLE" url="URL"/> -> [TITLE](URL)
    - <Cite refs={["..."]}/> -> clean or remove
    """
    if not text:
        return ""
    
    # Pattern 1: <Link url="..." title="..."/> or with title first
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
    # Pattern 2: remaining <Link url="..."/> without title
    text = re.sub(
        r'<Link\s+[^>]*?url="([^"]+)"[^>]*?\/?>',
        r'<\1>',
        text
    )
    # Pattern 3: <Cite refs={["..."]}/> -> clean up
    text = re.sub(r'<Cite\s+refs=\{[^}]*\}\s*\/?>', '', text)
    
    # Clean up any leftover empty angle brackets or excessive spaces around stripped citations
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
            # Check for multimodal or tool output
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
    
    # Check for text in code execution outputs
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
    If current_node_id is missing, falls back to topological/depth ordering.
    """
    if not mapping:
        return []
    
    # Method 1: Trace active branch backwards from current_node_id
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
    
    # Method 2: Fallback tree traversal from root nodes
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


def conversation_to_markdown(conv: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """
    Convert a ChatGPT conversation dictionary into an Obsidian-compatible Markdown string.
    Returns the markdown string and metadata.
    """
    title = conv.get("title") or "Untitled Conversation"
    conv_id = conv.get("id") or conv.get("conversation_id") or "unknown_id"
    create_time = conv.get("create_time")
    update_time = conv.get("update_time")
    
    mapping = conv.get("mapping") or {}
    current_node = conv.get("current_node")
    
    # Traverse tree to extract ordered messages
    messages = traverse_conversation_tree(mapping, current_node)
    
    # Detect primary model used in conversation
    model_name = "unknown"
    for msg in messages:
        author = msg.get("author", {})
        metadata = msg.get("metadata", {})
        if author.get("role") == "assistant":
            model_name = metadata.get("model_slug") or metadata.get("model") or model_name
            if model_name != "unknown":
                break
                
    iso_created = format_iso_timestamp(create_time)
    iso_updated = format_iso_timestamp(update_time or create_time)
    human_created = format_human_timestamp(create_time)
    
    # Safe title for YAML (prevent injection via newlines or unescaped quotes)
    safe_yaml_title = title.replace('\r', ' ').replace('\n', ' ').replace('"', '\\"').strip()
    
    chatgpt_url = f"https://chatgpt.com/c/{conv_id}" if conv_id and conv_id != "unknown_id" else ""
    
    # Obsidian Frontmatter
    lines = [
        "---",
        f'title: "{safe_yaml_title}"',
        f'conversation_id: "{conv_id}"',
        f'url: "{chatgpt_url}"',
        f'created: {iso_created}',
        f'updated: {iso_updated}',
        f'model: "{model_name}"',
        "tags:",
        "  - chatgpt-export",
        "---",
        "",
        f"# {title}",
        "",
        "> [!INFO] Conversation Details",
        f"> - **Created**: {human_created}",
        f"> - **Model**: `{model_name}`",
        f"> - **Link**: [{chatgpt_url}]({chatgpt_url})" if chatgpt_url else "",
        f"> - **ID**: `{conv_id}`",
        "",
        "---",
        ""
    ]
    # Remove any empty lines in the info block
    lines = [line for line in lines if line != ""]
    lines.insert(len(lines) - 2, "")
    lines.insert(len(lines) - 1, "")
    
    # Process and filter messages
    rendered_turns = []
    for msg in messages:
        author = msg.get("author", {})
        role = author.get("role", "unknown").lower()
        msg_time = msg.get("create_time")
        human_msg_time = format_human_timestamp(msg_time)
        content_obj = msg.get("content", {})
        body = extract_message_text(content_obj)
        
        # Check for tool calls or code interpreter attachments in metadata
        metadata = msg.get("metadata", {})
        code = ""
        if "aggregate_result" in metadata:
            code = metadata["aggregate_result"].get("code", "")
            
        # Skip empty turns (such as intermediate thought nodes, empty search steps, or empty system prompts)
        if not body and not code:
            continue
            
        # Role header
        if role == "user":
            header = "### 👤 User"
        elif role == "assistant":
            author_model = msg.get("metadata", {}).get("model_slug") or model_name
            header = f"### 🤖 Assistant ({author_model})"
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
        
        # Deduplication check:
        # If the previous turn was also assistant and the current turn is a duplicate or substring
        if rendered_turns and role == "assistant" and rendered_turns[-1]["role"] == "assistant":
            prev_body = rendered_turns[-1]["body"]
            # Case A: current body is already in previous body (e.g. streaming suffix)
            if body and body in prev_body:
                continue
            # Case B: previous body is a prefix of current body -> replace previous with full
            if prev_body and prev_body in body:
                rendered_turns[-1] = {"role": role, "body": body, "text": turn_text}
                continue
                
        rendered_turns.append({"role": role, "body": body, "text": turn_text})
        
    for turn in rendered_turns:
        lines.append(turn["text"])
        
    markdown_content = "\n".join(lines)
    meta = {
        "id": conv_id,
        "title": title,
        "create_time": create_time,
        "update_time": update_time,
        "message_count": len(rendered_turns),
        "model": model_name
    }
    return markdown_content, meta


def load_conversations_from_source(input_path: Path) -> List[Dict[str, Any]]:
    """
    Load ChatGPT conversations from:
    1. An official ChatGPT export ZIP archive (contains conversations.json)
    2. A standalone conversations.json or chatgpt_conversations_dump.json
    3. A single conversation JSON file
    """
    if not input_path.exists():
        raise FileNotFoundError(f"Source file not found: {input_path}")
        
    # Case 1: ZIP file
    if input_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(input_path, 'r') as zf:
            for fname in zf.namelist():
                if fname.endswith("conversations.json"):
                    with zf.open(fname) as f:
                        return json.load(f)
            raise ValueError(f"No 'conversations.json' found inside {input_path.name}")
            
    # Case 2: JSON file
    with open(input_path, "r", encoding="utf-8") as f:
        data = json.load(f)
        
    if isinstance(data, list):
        return data
    elif isinstance(data, dict):
        if "conversations" in data and isinstance(data["conversations"], list):
            return data["conversations"]
        elif "items" in data and isinstance(data["items"], list):
            return data["items"]
        # Single conversation object
        return [data]
        
    raise ValueError(f"Unrecognized data format in {input_path}")


def export_conversations(
    conversations: List[Dict[str, Any]],
    output_dir: Path,
    test_mode: bool = False,
    max_test_count: int = 5,
    force_overwrite: bool = False,
    create_backup: bool = True
) -> Dict[str, Any]:
    """
    Export list of conversations to Obsidian Markdown files.
    Respects resume tracking via _export_manifest.json and safe filenames.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "_export_manifest.json"
    
    # Load existing manifest for resume capability
    manifest: Dict[str, Any] = {}
    if manifest_path.exists():
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
        except Exception:
            manifest = {}
            
    exported_ids = set(manifest.get("exported_ids", []))
    used_filenames = set(manifest.get("files", {}).values())
    
    # If test mode, slice to batch size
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
    print(f"Destination: {output_dir.resolve()}\n")
    
    for i, conv in enumerate(targets, start=1):
        conv_id = conv.get("id") or conv.get("conversation_id") or f"conv_{i}"
        title = conv.get("title") or "Untitled Conversation"
        
        # Check if already exported and not forced
        if conv_id in exported_ids and not force_overwrite:
            stats["skipped"] += 1
            print(f"[{i}/{len(targets)}] ⏩ Skipped (already exported): {title}")
            continue
            
        try:
            md_content, meta = conversation_to_markdown(conv)
            
            # Determine unique safe filename
            base_filename = sanitize_filename(title)
            filename = f"{base_filename}.md"
            counter = 1
            
            # Deduplicate filenames in destination directory
            dest_file = output_dir / filename
            while (dest_file.exists() and not force_overwrite) or (filename in used_filenames and conv_id != manifest.get("files_reverse", {}).get(filename)):
                filename = f"{base_filename} ({counter}).md"
                dest_file = output_dir / filename
                counter += 1
                
            # If force overwrite and file exists and backup requested
            if dest_file.exists() and force_overwrite and create_backup:
                bak_file = output_dir / f"{dest_file.stem}_{datetime.now().strftime('%Y%m%d%H%M%S')}.bak"
                dest_file.rename(bak_file)
                
            # Security verification: Ensure file cannot escape output_dir
            resolved_dest = dest_file.resolve()
            resolved_out = output_dir.resolve()
            if not (resolved_dest == resolved_out or resolved_out in resolved_dest.parents):
                raise ValueError(f"Security: Target path '{dest_file}' attempts directory traversal.")

            # Write markdown file
            with open(dest_file, "w", encoding="utf-8") as f:
                f.write(md_content)
                
            stats["exported"] += 1
            stats["files_created"].append(dest_file.name)
            exported_ids.add(conv_id)
            used_filenames.add(dest_file.name)
            
            # Update manifest mappings
            if "files" not in manifest:
                manifest["files"] = {}
            if "files_reverse" not in manifest:
                manifest["files_reverse"] = {}
                
            manifest["files"][conv_id] = dest_file.name
            manifest["files_reverse"][dest_file.name] = conv_id
            
            print(f"[{i}/{len(targets)}] ✅ Exported: {dest_file.name} ({meta['message_count']} msgs)")
            
        except Exception as e:
            stats["failed"] += 1
            err_msg = f"Failed conversation '{title}' (ID: {conv_id}): {str(e)}"
            stats["errors"].append(err_msg)
            print(f"[{i}/{len(targets)}] ❌ Error: {err_msg}", file=sys.stderr)
            
    # Save updated manifest
    manifest["exported_ids"] = list(exported_ids)
    manifest["last_updated"] = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
        
    # Generate and write summary report
    summary_path = output_dir / "_export_summary.md"
    generate_summary_report(stats, summary_path, test_mode)
    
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


def main():
    parser = argparse.ArgumentParser(
        description="Export ChatGPT conversation history to Obsidian Markdown files."
    )
    parser.add_argument(
        "-i", "--input",
        type=str,
        help="Path to ChatGPT conversations JSON file or official export ZIP."
    )
    parser.add_argument(
        "-d", "--dest",
        type=str,
        help="Path to destination Obsidian vault folder."
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="Test mode: Export only first 5 conversations for inspection."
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
    
    # Interactive prompt if input is omitted
    input_str = args.input
    if not input_str:
        print("\n=== ChatGPT Obsidian Exporter ===")
        print("Please provide the path to your conversations JSON dump or export ZIP.")
        input_str = input("Input File Path: ").strip().strip('"\'')
        
    if not input_str:
        print("Error: No input file specified. Exiting.")
        sys.exit(1)
        
    input_path = Path(input_str).expanduser().resolve()
    
    # Interactive prompt if destination is omitted
    dest_str = args.dest
    if not dest_str:
        print("\nPlease specify the destination folder (e.g. inside your Obsidian Vault).")
        dest_str = input("Destination Folder Path: ").strip().strip('"\'')
        
    if not dest_str:
        print("Error: No destination folder specified. Exiting.")
        sys.exit(1)
        
    dest_path = Path(dest_str).expanduser().resolve()
    
    try:
        conversations = load_conversations_from_source(input_path)
        print(f"Loaded {len(conversations)} conversations from {input_path.name}")
        
        export_conversations(
            conversations=conversations,
            output_dir=dest_path,
            test_mode=args.test,
            max_test_count=args.test_count,
            force_overwrite=args.force,
            create_backup=not args.no_backup
        )
    except Exception as e:
        print(f"\n❌ Error during execution: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
