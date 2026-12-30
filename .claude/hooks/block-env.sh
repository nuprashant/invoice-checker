#!/bin/bash
# PreToolUse: refuse .env files
input=$(cat)
file=$(echo "$input" | jq -r '.tool_input.file_path // empty')
cmd=$(echo "$input" | jq -r '.tool_input.command // empty')
name=$(basename "$file")
if [ "$name" = ".env" ] || echo "$cmd" | grep -Eq '(^|[^A-Za-z0-9_.])\.env([^A-Za-z0-9_]|$)'; then
  echo "Blocked: .env holds secrets. Use the variable names, never the values." >&2
  exit 2
fi
exit 0
