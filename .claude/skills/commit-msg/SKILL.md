---
name: commit-msg
description: Write a conventional commit message for the staged changes. Use when the user asks for a commit message.
allowed-tools: Bash(git diff *)
---
Write one conventional commit message for these staged changes.

Staged diff:
!`git diff --staged`

Rules:
- First line: type(scope): summary, under 72 characters. Types: feat, fix, docs, test, refactor, chore.
- Then a blank line and up to 3 short lines on what changed and why.
- If the diff is empty, say nothing is staged and stop.
- Print the message only. Do not run git commit.
