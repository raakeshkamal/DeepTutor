# Build sources for `session-real.html`

`session-real.html` is generated. This folder holds the sources that make it,
so the render can be rebuilt on any machine that has the repository.

Nothing here is hand-written HTML. Edit these files and re-run the build.

## Files

| File | Role |
| --- | --- |
| `build_chat.py` | Reads the session databases and assembles the session page. Entry point. |
| `build_home.py` | Reads the path store and assembles the home grid from live topics. |
| `home-extra.css` | Home-only styles: review banner and path cards. |
| `render_lib.py` | Markdown renderer for tutor prose (code cards, tables, headings). |
| `chat.css` | Base styles: paper palette, rail, thread, cards. |
| `chat-extra.css` | Activity footer, question states, rings, minimap, dark theme. |
| `ui.js` | Interactions: theme, footer disclosure, answer states, copy, edit, branches. |
| `confetti.js` | Port of `LevelUpCelebration.tsx`, fired at the cleared gate. |

## Rebuild

```bash
cd mockups/frontend-redesign/render
uv run python build_chat.py
uv run python build_home.py
```

The script resolves every path from its own location, so the working directory
does not matter. It writes `../session-real.html`.

## Data

The build opens two SQLite files read-only:

- `$DEEPTUTOR_HOME/data/user/chat_history.db`
- `$DEEPTUTOR_HOME/data/user/workspace/learning/mastery/mastery.sqlite3`

`DEEPTUTOR_HOME` defaults to `~/deeptutor`. The session is pinned by
`SID` (the conversation) and `PID` (the path) near the top of `build_chat.py`.

## Limits worth knowing

- **Turn footers.** Time and tool calls come from `turns` and `turn_events`.
  Token totals and cache hit rate come from the `done` event's `usage_summary`.
  Older turns stored no usage, so they show time and tool calls only. No figure
  is estimated.
- **The open question.** Its four parts and difficulties are the real pending
  question from the live app. They are written into `OPEN_PARTS` because the
  quiz result stores only a summary, not the part list.
- **Edit and branch navigation** are local to the render. Nothing is written
  back to the session.
