#!/bin/bash
# PostToolUse: format the file Claude just changed
file=$(jq -r '.tool_input.file_path // empty')
[ -z "$file" ] && exit 0
case "$file" in
  *.py) ruff format "$file" >/dev/null 2>&1 ;;
  *.js|*.ts|*.json) npx --yes prettier --write "$file" >/dev/null 2>&1 ;;
esac
exit 0
