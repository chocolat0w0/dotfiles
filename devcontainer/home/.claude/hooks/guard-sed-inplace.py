#!/usr/bin/env python3
"""`sed -i`（`--in-place`）によるファイルの書き換えを止める PreToolUse フック。

`sed -i` は一時ファイルを書いてから元のファイルと差し替えるので、シンボリックリンク（dotfiles から
配布した設定など）を通常のファイルに置き換え、devcontainer の /workspace（virtiofs）では元の権限も
引き継げない。元のファイルをそのまま書き換える Edit ツールか python へ案内する。
対象は直接の呼び出しと xargs / find -exec 経由までで、`bash -c` などの文字列の中は見ない。
"""

import json
import os
import re
import shlex
import sys

GUIDE = (
    "`sed -i` は一時ファイルとの差し替えでファイルを書き換えるため、シンボリックリンクを通常のファイルに"
    "置き換え、/workspace（virtiofs）では権限も引き継げません。"
    "ファイルの書き換えは Edit ツールか、python3 で読み込んで同じファイルへ書き戻す方法を使ってください。"
    "置換の結果を確かめるだけなら `-i` を付けずに sed を実行してください。"
)

# 改行もコマンドの区切りとして扱う。shlex は記号の連なり（`;\n` など）を 1 語にまとめるので、
# この文字だけからなる語を区切りとみなす
SEPARATOR_CHARS = set(";&|()\n")
SEPARATOR_WORDS = {"{", "}"}
HEREDOC = re.compile(r"<<(?!<)-?\s*(['\"]?)([A-Za-z_][\w.-]*)\1")
PREFIX_WORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "command", "env", "sudo", "time", "exec"}
SED_PROGRAMS = {"sed", "gsed"}
# 後ろに続く引数で別のコマンドを実行する find のアクション
FIND_EXEC_ACTIONS = {"-exec", "-execdir", "-ok", "-okdir"}
# 値を取る sed の短いオプション（値は同じ語の残りか、次の語）
SHORT_OPTS_WITH_VALUE = {"e", "f", "l"}
# 値を取る sed の長いオプション。GNU sed は一意な前方一致の省略形も受け付ける
LONG_OPTS_WITH_VALUE = ("--expression", "--file", "--line-length")


def strip_heredocs(command: str) -> str:
    """ヒアドキュメントの本文を取り除く。本文はコマンドではなくデータなので、判定の対象から外す。"""
    lines, delimiters = [], []
    for line in command.split("\n"):
        if delimiters:
            if line.lstrip("\t") == delimiters[0]:
                delimiters.pop(0)
            continue
        lines.append(line)
        delimiters = [m.group(2) for m in HEREDOC.finditer(line)]
    return "\n".join(lines)


def split_commands(command: str) -> list[list[str]]:
    """ヒアドキュメントの本文を除き、引用符を解釈したうえで、区切り記号と改行ごとの単語列に分ける。"""
    command = strip_heredocs(command).replace("\\\n", " ")
    lexer = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        tokens = command.split()
    commands, current = [], []
    for token in tokens:
        if token in SEPARATOR_WORDS or set(token) <= SEPARATOR_CHARS:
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


def is_sed(word: str) -> bool:
    return os.path.basename(word) in SED_PROGRAMS


def sed_args_list(words: list[str]) -> list[list[str]]:
    """直接の呼び出しと、xargs や find -exec 経由の呼び出しから、sed に渡る引数を集める。"""
    words = strip_prefix(words)
    if not words:
        return []
    if is_sed(words[0]):
        return [words[1:]]
    program = os.path.basename(words[0])
    if program == "xargs":
        for i, word in enumerate(words[1:], start=1):
            if is_sed(word):
                return [words[i + 1 :]]
        return []
    if program == "find":
        return [words[i + 1 :] for i in range(1, len(words) - 1) if words[i] in FIND_EXEC_ACTIONS and is_sed(words[i + 1])]
    return []


def edits_in_place(args: list[str]) -> bool:
    # GNU sed はファイル名の後ろに置いたオプションも解釈するので、`--` までを全部見る
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            return False
        if arg.startswith("--"):
            name, has_value, _ = arg.partition("=")
            if len(name) >= 3 and "--in-place".startswith(name):
                return True
            if not has_value and len(name) >= 3 and any(opt.startswith(name) for opt in LONG_OPTS_WITH_VALUE):
                i += 1
            continue
        if arg.startswith("-") and arg != "-":
            for j, ch in enumerate(arg[1:], start=1):
                if ch == "i":
                    return True
                if ch in SHORT_OPTS_WITH_VALUE:
                    if j == len(arg) - 1:
                        i += 1
                    break
    return False


def main() -> None:
    payload = json.load(sys.stdin)
    command = payload.get("tool_input", {}).get("command", "")
    if any(edits_in_place(args) for words in split_commands(command) for args in sed_args_list(words)):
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
