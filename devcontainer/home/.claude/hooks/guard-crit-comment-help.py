#!/usr/bin/env python3
"""`crit comment` に `--help` / `-h` を付けた呼び出しを止める PreToolUse フック。

`crit comment` はヘルプのオプションを解釈せず、引数をそのままコメントの本文として登録する。
使い方は書き込みのない `crit help` で確かめられるので、そちらへ案内する。
"""

import json
import os
import shlex
import sys

GUIDE = (
    "`crit comment` は `--help` / `-h` をコメントの本文として登録します。"
    "使い方は `crit help`（サブコマンドごとのヘルプはなく、全体の一覧に comment の書式も載っています）"
    "か、crit-cli スキルで確かめてください。"
)

SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", "{", "}"}
PREFIX_WORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "command", "env", "sudo", "time", "exec"}
HELP_OPTS = {"--help", "-h"}


def split_commands(command: str) -> list[list[str]]:
    """引用符を解釈したうえで、区切り記号ごとの単語列に分ける。"""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        tokens = command.split()
    commands, current = [], []
    for token in tokens:
        if token in SEPARATORS:
            if current:
                commands.append(current)
            current = []
        else:
            current.append(token)
    if current:
        commands.append(current)
    return commands


def strip_prefix(words: list[str]) -> list[str]:
    while words and (words[0] in PREFIX_WORDS or ("=" in words[0] and not words[0].startswith("-"))):
        words = words[1:]
    return words


def is_crit_comment_help(words: list[str]) -> bool:
    words = strip_prefix(words)
    if len(words) < 2 or os.path.basename(words[0]) != "crit" or words[1] != "comment":
        return False
    return any(arg in HELP_OPTS for arg in words[2:])


def main() -> None:
    payload = json.load(sys.stdin)
    command = payload.get("tool_input", {}).get("command", "")
    if any(is_crit_comment_help(words) for words in split_commands(command)):
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": GUIDE,
                    }
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
