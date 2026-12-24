"""Pending-prompt record tests (TR-7 DD-6, FR-16)."""

from __future__ import annotations

import json

from expenses.state.prompts import PendingPromptStore


def test_empty_without_a_file(tmp_path):
    store = PendingPromptStore(tmp_path / "prompts.json")
    assert store.all() == []
    assert not (tmp_path / "prompts.json").exists()  # reading never creates it


def test_add_then_all_in_order(tmp_path):
    store = PendingPromptStore(tmp_path / "prompts.json")
    store.add(42, 101)
    store.add(42, 102)
    assert store.all() == [(42, 101), (42, 102)]


def test_persists_across_instances(tmp_path):
    path = tmp_path / "prompts.json"
    PendingPromptStore(path).add(42, 101)
    assert PendingPromptStore(path).all() == [(42, 101)]


def test_add_is_idempotent(tmp_path):
    store = PendingPromptStore(tmp_path / "prompts.json")
    store.add(42, 101)
    store.add(42, 101)
    assert store.all() == [(42, 101)]


def test_same_message_id_in_another_chat_is_a_different_prompt(tmp_path):
    store = PendingPromptStore(tmp_path / "prompts.json")
    store.add(42, 101)
    store.add(43, 101)
    store.discard(42, 101)
    assert store.all() == [(43, 101)]


def test_discard_removes_only_that_prompt(tmp_path):
    store = PendingPromptStore(tmp_path / "prompts.json")
    store.add(42, 101)
    store.add(42, 102)
    store.discard(42, 101)
    assert store.all() == [(42, 102)]


def test_discard_of_an_unknown_prompt_is_a_no_op(tmp_path):
    path = tmp_path / "prompts.json"
    store = PendingPromptStore(path)
    store.discard(42, 101)
    assert store.all() == [] and not path.exists()


def test_creates_the_parent_directory(tmp_path):
    path = tmp_path / "state" / "prompts.json"
    PendingPromptStore(path).add(42, 101)
    assert path.exists()


def test_rewrite_is_atomic_and_leaves_no_temporary_file(tmp_path):
    path = tmp_path / "prompts.json"
    store = PendingPromptStore(path)
    store.add(42, 101)
    store.discard(42, 101)
    assert [entry.name for entry in tmp_path.iterdir()] == ["prompts.json"]
    assert json.loads(path.read_text(encoding="utf-8")) == {"prompts": []}


def test_file_format(tmp_path):
    path = tmp_path / "prompts.json"
    PendingPromptStore(path).add(42, 101)
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "prompts": [{"chat_id": 42, "message_id": 101}]
    }


def test_corrupt_file_reads_as_empty_and_is_replaced_on_the_next_write(tmp_path):
    path = tmp_path / "prompts.json"
    path.write_text('{"prompts": [{"chat_id": 4', encoding="utf-8")  # torn write
    store = PendingPromptStore(path)
    assert store.all() == []

    store.add(42, 101)
    assert store.all() == [(42, 101)]


def test_unexpected_document_shapes_read_as_empty(tmp_path):
    path = tmp_path / "prompts.json"
    for content in ("[]", "{}", '{"prompts": 3}', "null", ""):
        path.write_text(content, encoding="utf-8")
        assert PendingPromptStore(path).all() == [], content


def test_malformed_entries_are_skipped(tmp_path):
    path = tmp_path / "prompts.json"
    path.write_text(
        json.dumps(
            {
                "prompts": [
                    {"chat_id": 42, "message_id": 101},
                    {"chat_id": 42},
                    "nonsense",
                    {"chat_id": "x", "message_id": 5},
                    {"chat_id": 42, "message_id": 102},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert PendingPromptStore(path).all() == [(42, 101), (42, 102)]
