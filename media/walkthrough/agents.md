# AI agents

Registration installs, for each agent you choose:

- **Antigravity**: a plugin in `~/.gemini/config/plugins/`;
- **Claude Code**: the `citation-evidence` skill in `~/.claude/skills/`;
- **VS Code**: an MCP server entry (optional).

By default agents use the low-token `ra` CLI; the stdio MCP server is an opt-in fallback (`openScriptorium.researchAssistant.mcpFallback`).

To make the citation rules part of a specific repository, run **Research Assistant: Install Citation Rules in Workspace**.
