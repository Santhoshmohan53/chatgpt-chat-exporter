#!/usr/bin/env python3
"""
Unit and Integration Tests for ChatGPT to Obsidian Exporter
===========================================================
Validates:
1. Message tree resolution and ordering.
2. Windows filename sanitization and reserved name guarding.
3. YAML frontmatter generation and Obsidian compatibility.
4. Tool outputs, code interpreter blocks, and citations.
5. Deduplication and collision handling.
6. Manifest tracking and resume behavior.
"""

import os
import sys
import json
import shutil
import unittest
from pathlib import Path

# Ensure UTF-8 output on Windows consoles
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent))
from export_to_obsidian import (
    sanitize_filename,
    traverse_conversation_tree,
    conversation_to_markdown,
    export_conversations,
    load_conversations_from_source,
    identify_last_successful_run,
    filter_conversations_since,
    generate_dashboard_file,
    fetch_incremental_conversations_from_web
)
from unittest.mock import patch, MagicMock


def create_mock_conversation(
    conv_id: str,
    title: str,
    messages: list
) -> dict:
    """Helper to create a realistic ChatGPT conversation dictionary."""
    mapping = {}
    parent_id = None
    node_ids = []
    
    # Root node (system anchor)
    root_id = f"node_root_{conv_id}"
    mapping[root_id] = {
        "id": root_id,
        "parent": None,
        "children": [],
        "message": None
    }
    parent_id = root_id
    
    for i, (role, text, extra) in enumerate(messages):
        nid = f"node_{conv_id}_{i}"
        node_ids.append(nid)
        mapping[parent_id]["children"].append(nid)
        
        msg_obj = {
            "id": f"msg_{conv_id}_{i}",
            "author": {"role": role, "name": extra.get("name") if extra else None},
            "create_time": 1710000000 + (i * 60),
            "content": {
                "content_type": extra.get("content_type", "text") if extra else "text",
                "parts": [text] if isinstance(text, str) else text
            },
            "metadata": extra.get("metadata", {}) if extra else {}
        }
        
        mapping[nid] = {
            "id": nid,
            "parent": parent_id,
            "children": [],
            "message": msg_obj
        }
        parent_id = nid
        
    return {
        "id": conv_id,
        "title": title,
        "create_time": 1710000000,
        "update_time": 1710000500,
        "current_node": node_ids[-1] if node_ids else root_id,
        "mapping": mapping
    }


class TestChatGPTExporter(unittest.TestCase):
    
    def setUp(self):
        self.test_dir = Path(__file__).parent / "test_output_vault"
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir)
        self.test_dir.mkdir(parents=True, exist_ok=True)
        
    def tearDown(self):
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir)

    def test_sanitize_filename(self):
        # Illegal characters in Windows: < > : " / \ | ? *
        raw = 'What is C++?: An <Ultimate> "Guide" | Part 1/2 *Draft*'
        clean = sanitize_filename(raw)
        self.assertNotIn(":", clean)
        self.assertNotIn("<", clean)
        self.assertNotIn(">", clean)
        self.assertNotIn('"', clean)
        self.assertNotIn("|", clean)
        self.assertNotIn("/", clean)
        self.assertNotIn("\\", clean)
        self.assertNotIn("?", clean)
        self.assertNotIn("*", clean)
        self.assertEqual(clean, "What is C++- An -Ultimate- -Guide- - Part 1-2 -Draft")
        
        # Windows reserved device names
        self.assertEqual(sanitize_filename("CON"), "_CON")
        self.assertEqual(sanitize_filename("prn.txt"), "_prn.txt")
        self.assertEqual(sanitize_filename("NUL"), "_NUL")
        
        # Empty title
        self.assertEqual(sanitize_filename(""), "Untitled Conversation")
        self.assertEqual(sanitize_filename("   "), "Untitled Conversation")

    def test_message_ordering_and_tree_resolution(self):
        conv = create_mock_conversation(
            conv_id="conv_order_123",
            title="Linear Order Test",
            messages=[
                ("user", "Hello step 1", {}),
                ("assistant", "Response step 2", {"metadata": {"model_slug": "gpt-4o"}}),
                ("user", "Follow-up step 3", {}),
                ("assistant", "Response step 4", {"metadata": {"model_slug": "gpt-4o"}})
            ]
        )
        
        messages = traverse_conversation_tree(conv["mapping"], conv["current_node"])
        self.assertEqual(len(messages), 4)
        self.assertEqual(messages[0]["content"]["parts"][0], "Hello step 1")
        self.assertEqual(messages[1]["content"]["parts"][0], "Response step 2")
        self.assertEqual(messages[2]["content"]["parts"][0], "Follow-up step 3")
        self.assertEqual(messages[3]["content"]["parts"][0], "Response step 4")

    def test_markdown_and_frontmatter_formatting(self):
        conv = create_mock_conversation(
            conv_id="conv_md_456",
            title="Python Fibonacci Generator",
            messages=[
                ("user", "Write a python fibonacci function.", {}),
                ("assistant", "Here is the code:\n```python\ndef fib(n):\n    return n\n```", {"metadata": {"model_slug": "gpt-4o"}})
            ]
        )
        
        md_text, meta = conversation_to_markdown(conv)
        
        # Frontmatter assertions
        self.assertIn("---", md_text)
        self.assertIn('title: "Python Fibonacci Generator"', md_text)
        self.assertIn('conversation_id: "conv_md_456"', md_text)
        self.assertIn('model: "gpt-4o"', md_text)
        self.assertIn("tags:", md_text)
        self.assertIn("- chatgpt-export", md_text)
        
        # Message content assertions
        self.assertIn("### 👤 User", md_text)
        self.assertIn("Write a python fibonacci function.", md_text)
        self.assertIn("### 🤖 Assistant (gpt-4o)", md_text)
        self.assertIn("def fib(n):", md_text)
        self.assertEqual(meta["message_count"], 2)

    def test_tool_output_and_code_interpreter(self):
        conv = create_mock_conversation(
            conv_id="conv_tool_789",
            title="Data Analysis with Python Tool",
            messages=[
                ("user", "Compute mean of [1, 2, 3, 4, 10]", {}),
                ("assistant", "Let me compute that.", {
                    "metadata": {
                        "aggregate_result": {
                            "code": "import numpy as np\nnp.mean([1, 2, 3, 4, 10])"
                        }
                    }
                }),
                ("tool", "4.0", {
                    "name": "python",
                    "content_type": "execution_output"
                }),
                ("assistant", "The mean is 4.0.", {"metadata": {"model_slug": "gpt-4o"}})
            ]
        )
        
        md_text, meta = conversation_to_markdown(conv)
        self.assertIn("import numpy as np", md_text)
        self.assertIn("### 🛠️ Tool: python", md_text)
        self.assertIn("4.0", md_text)
        self.assertIn("The mean is 4.0.", md_text)

    def test_export_batch_and_deduplication(self):
        # Two conversations with the same title
        convs = [
            create_mock_conversation("c1", "Meeting Notes", [("user", "Hello", {}), ("assistant", "Hi", {})]),
            create_mock_conversation("c2", "Meeting Notes", [("user", "Notes 2", {}), ("assistant", "Recorded", {})]),
            create_mock_conversation("c3", "Unique Title", [("user", "Test", {}), ("assistant", "Pass", {})])
        ]
        
        # First export
        stats = export_conversations(convs, self.test_dir, test_mode=False)
        self.assertEqual(stats["exported"], 3)
        self.assertEqual(stats["skipped"], 0)
        self.assertEqual(stats["failed"], 0)
        
        # Verify filenames: Meeting Notes.md and Meeting Notes (1).md
        f1 = self.test_dir / "Meeting Notes.md"
        f2 = self.test_dir / "Meeting Notes (1).md"
        f3 = self.test_dir / "Unique Title.md"
        manifest_file = self.test_dir / "_export_manifest.json"
        summary_file = self.test_dir / "_export_summary.md"
        
        self.assertTrue(f1.exists())
        self.assertTrue(f2.exists())
        self.assertTrue(f3.exists())
        self.assertTrue(manifest_file.exists())
        self.assertTrue(summary_file.exists())

        # Second export (Testing Resume / Skipped)
        stats2 = export_conversations(convs, self.test_dir, test_mode=False)
        self.assertEqual(stats2["exported"], 0)
        self.assertEqual(stats2["skipped"], 3)
        self.assertEqual(stats2["failed"], 0)

    def test_test_mode_batch_slicing(self):
        # 10 conversations
        convs = [
            create_mock_conversation(f"c_{i}", f"Chat {i}", [("user", f"msg {i}", {})])
            for i in range(10)
        ]
        
        stats = export_conversations(convs, self.test_dir, test_mode=True, max_test_count=3)
        self.assertEqual(stats["target_count"], 3)
        self.assertEqual(stats["exported"], 3)
        
        # Only 3 markdown files + manifest + summary
        md_files = list(self.test_dir.glob("Chat *.md"))
        self.assertEqual(len(md_files), 3)

    def test_identify_last_successful_run_from_manifest(self):
        # Create a mock manifest
        manifest_path = self.test_dir / "_export_manifest.json"
        manifest_data = {
            "exported_ids": ["chat_001", "chat_002"],
            "last_export_timestamp": 1729680000.0,
            "last_chat_id": "chat_002",
            "files": {"chat_001": "Chat 1.md", "chat_002": "Chat 2.md"}
        }
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest_data, f)

        latest_ts, latest_id, exported_ids, _ = identify_last_successful_run([manifest_path])
        self.assertEqual(latest_ts, 1729680000.0)
        self.assertEqual(latest_id, "chat_002")
        self.assertIn("chat_001", exported_ids)
        self.assertIn("chat_002", exported_ids)

    def test_identify_last_successful_run_fallback_scan(self):
        # Create mock notes with frontmatter in test_dir
        note1 = self.test_dir / "Note1.md"
        note1.write_text(
            '---\ntitle: "Note 1"\nconversation_id: "id_alpha"\nupdated: 2026-10-25T10:00:00Z\n---\n# Note 1\n',
            encoding="utf-8"
        )
        note2 = self.test_dir / "ChatGPT-Note Two-20261028-1430.md"
        note2.write_text(
            '---\ntitle: "Note 2"\nconversation_id: "id_beta"\nupdated: 2026-10-28T14:30:00Z\n---\n# Note 2\n',
            encoding="utf-8"
        )

        latest_ts, latest_id, exported_ids, _ = identify_last_successful_run(
            manifest_paths=[],
            vault_dir=self.test_dir
        )
        self.assertIsNotNone(latest_ts)
        self.assertEqual(latest_id, "id_beta")
        self.assertIn("id_alpha", exported_ids)
        self.assertIn("id_beta", exported_ids)

    def test_filter_conversations_since(self):
        cutoff_ts = 1720000000.0
        c_old = {"id": "c_old", "title": "Old", "update_time": 1710000000.0}
        c_cutoff = {"id": "c_cut", "title": "Cutoff", "update_time": 1720000000.0}
        c_new1 = {"id": "c_new1", "title": "New 1", "update_time": 1730000000.0}
        c_new2 = {"id": "c_new2", "title": "New 2", "update_time": 1740000000.0}

        convs = [c_old, c_cutoff, c_new1, c_new2]
        filtered = filter_conversations_since(convs, since_timestamp=cutoff_ts)
        self.assertEqual(len(filtered), 2)
        self.assertEqual([c["id"] for c in filtered], ["c_new1", "c_new2"])

        # Also test with since_id
        filtered_by_id = filter_conversations_since(convs, since_id="c_new1")
        self.assertNotIn("c_new1", [c["id"] for c in filtered_by_id])

    def test_dual_export_desktop_and_vault(self):
        desktop_dir = self.test_dir / "Desktop"
        vault_dir = self.test_dir / "Vault"
        desktop_dir.mkdir()
        vault_dir.mkdir()

        conv = create_mock_conversation(
            "conv_dual_999",
            "Dual Export Test",
            [
                ("user", "Hello dual export", {}),
                ("assistant", "Greetings from the assistant", {"metadata": {"model_slug": "gpt-4o"}})
            ]
        )
        conv["create_time"] = 1729680000
        conv["update_time"] = 1729680500

        stats = export_conversations(
            conversations=[conv],
            output_dir=vault_dir,
            desktop_dir=desktop_dir,
            vault_dir=vault_dir,
            test_mode=False
        )

        self.assertEqual(stats["exported"], 1)

        # Check vault file
        vault_files = list(vault_dir.glob("Dual Export Test.md"))
        self.assertEqual(len(vault_files), 1)
        vault_text = vault_files[0].read_text(encoding="utf-8")
        self.assertIn('conversation_id: "conv_dual_999"', vault_text)
        self.assertIn('**Number:** 1', vault_text)
        self.assertIn('**Date:**', vault_text)
        self.assertIn('**Time:**', vault_text)
        self.assertIn('## Prompt:', vault_text)
        self.assertIn('## Response:', vault_text)

        # Check desktop file (ChatGPT-{title}-{slug}.md)
        desktop_files = list(desktop_dir.glob("ChatGPT-Dual Export Test-*.md"))
        self.assertEqual(len(desktop_files), 1)
        desktop_text = desktop_files[0].read_text(encoding="utf-8")
        self.assertIn('Chat ID:', desktop_text)
        self.assertIn('User Input:', desktop_text) if 'User Input:' in desktop_text else self.assertIn('## Prompt:', desktop_text)
        self.assertIn('## Response:', desktop_text)

        # Check dashboard generated in vault
        dashboard_file = vault_dir / "ChatGPT Dashboard.md"
        self.assertTrue(dashboard_file.exists())
        self.assertIn("dataview", dashboard_file.read_text(encoding="utf-8").lower())

    @patch("urllib.request.urlopen")
    def test_web_fetch_incremental_pagination_break(self, mock_urlopen):
        # Mock responses: 1st call is conversations list, 2nd call is conversation detail
        list_response_data = {
            "items": [
                {"id": "conv_web_new", "title": "New Web Chat", "update_time": 1730000000.0},
                {"id": "conv_web_old", "title": "Old Web Chat", "update_time": 1710000000.0}
            ],
            "total": 2,
            "limit": 50,
            "offset": 0
        }
        detail_response_data = {
            "id": "conv_web_new",
            "title": "New Web Chat",
            "create_time": 1730000000.0,
            "update_time": 1730000000.0,
            "mapping": {
                "root": {"id": "root", "parent": None, "children": ["msg_1"], "message": None},
                "msg_1": {
                    "id": "msg_1",
                    "parent": "root",
                    "children": [],
                    "message": {
                        "author": {"role": "user"},
                        "content": {"content_type": "text", "parts": ["Hi web"]},
                        "create_time": 1730000000.0
                    }
                }
            },
            "current_node": "msg_1"
        }

        def mock_side_effect(req, timeout=30):
            url = req.full_url
            mock_resp = MagicMock()
            mock_resp.status = 200
            if "conversations?" in url:
                mock_resp.read.return_value = json.dumps(list_response_data).encode("utf-8")
            elif "conversation/" in url:
                mock_resp.read.return_value = json.dumps(detail_response_data).encode("utf-8")
            # Context manager support
            mock_resp.__enter__.return_value = mock_resp
            mock_resp.__exit__.return_value = False
            return mock_resp

        mock_urlopen.side_effect = mock_side_effect

        # Since timestamp is set to 1720000000.0:
        # conv_web_new (1730000000.0) is > 1720000000.0 (kept)
        # conv_web_old (1710000000.0) is <= 1720000000.0 (triggers pagination break)
        results = fetch_incremental_conversations_from_web(
            token="test_bearer_token",
            since_timestamp=1720000000.0
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], "conv_web_new")


if __name__ == "__main__":
    unittest.main()
