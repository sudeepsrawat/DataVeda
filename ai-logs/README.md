# AI logs

`claude-code-session.jsonl` is the full Claude Code session for this round (one JSON event per line: my prompts,
the assistant's replies, tool calls and results), exported unedited except for one redaction: my personal email
address is replaced by `[redacted-email]`. A scan for API keys/tokens (Google, OpenAI-style, GitHub, bearer) found
none; no `.env` was ever created, because the real run used a local Ollama model.

Where to look for how I steered the tool: the verifier-hardening after the first real run (model obeyed the CTR-13
injected note), the Meera critique in PLAN.md, the amendment-failure bug found while answering defense Q3, and the
fresh-clone check that caught the Windows line-ending diffs.
