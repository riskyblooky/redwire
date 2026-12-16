# AI writing skills

Guidance text for RedWire's AI writing features. These files are RedWire's own
work, written for this project and covered by the repository's Apache-2.0
license like the rest of the source.

| File | Purpose | Used by |
|---|---|---|
| `review-checklist.md` | What the reviewer looks for in a draft field, by severity | The editor's **Review** action (`mode: "review"` on `/ai/chat`) |
| `field-writing.md` | What each record field is for and how to write it | **Draft with AI** (`POST /ai/draft`): the target field's paragraph plus the Voice section |
| `evidence-standards.md` | What a finding of each type must show, and what is not enough on its own | Not wired in yet |

`backend/utils/writing_skills.py` reads these from disk and builds the prompt
around them. Edit the Markdown to change the guidance; no code change is
needed, but the backend caches each file after first read, so restart it.

`field-writing.md`'s Voice and assistant-rules sections and each field's
paragraph are also the shipped defaults of the admin prompts (Admin → AI
Assistant → Prompts, `utils/ai_prompts.py`); an admin override replaces the
file's text for that prompt.

Keep the files as plain Markdown with no front matter. They are pasted into an
LLM prompt as they are.
