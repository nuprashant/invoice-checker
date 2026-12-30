---
name: explain-for-client
description: Turn a code diff into a plain-English change note for a client who does not read code.
argument-hint: "[git range, for example HEAD~1..HEAD]"
allowed-tools: Bash(git diff *) Bash(git log *)
---
Write a change note about the changes in $ARGUMENTS. If no range is given, use the last commit.

Run git log --oneline and git diff for that range to see what changed.

Format:
- Title: one line on what the client can now do.
- What changed: 2 to 4 short sentences with no code words.
- What you need to do: write Nothing if nothing.
- Risk: one line.
