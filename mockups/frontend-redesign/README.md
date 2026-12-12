# Frontend redesign mockups

Two screens only: the home page and the mastery session page.
Open `home.html` and `session-real.html` in any browser. No server is needed.
The pages use the real brand files from `web/public/brand/`.

## What the photos showed

- One clear next action per card, with a short “then” line under it.
- Progress written as plain figures, never colour alone.
- One blue hue for progress, with dark blue for mastered work.
- A rust-brown button for the single primary action on a card.
- Status words beside every objective: mastered, review due, you are here.
- Future objectives sit grayed out with a plain circle. No lock words.
- The tutor teaches in the centre column, in a serif face.
- Questions, grades, and explanations get their own cards in that column.
- The end of a session gives counts and a clear stopping point.
- Mobile is one column. The path rail moves below the lesson.

## Home page (`home.html`)

- The live topic grid, improved: a reviews banner over three columns of path
  cards, each with its percent ring, last-studied time, and footer counts.
- Every fact appears once: due counts live in the banner and on their card,
  a waiting question is marked only on the card that has one.
- Titles wrap to two lines. Nothing is cut mid-word.
- The header, cards, rings, and page width are the session page's own, so
  travelling from a card into a session feels like moving within one app.
- Built from the live path store by `render/build_home.py`.

## How the moments map to the backend

- Lesson text is the tutor turn stream from `mastery_prepare_lesson`.
- The question card comes from the `mastery_quiz` tool result.
- The verdict card comes from the `mastery_grade` result on the next turn.
- The explanation card comes from `mastery_assess`.
- A paused clarification inside a turn uses the `ask_user` tool result.
- Session state, drafts, and replay stay in `ChatStateAdapter.tsx`.
- Live map changes arrive on the `/ws/mastery-paths` socket.
- Turn commands travel on `/ws` as protocol version `2.0` commands.

## What a due review does

- Only mastered objectives enter the review queue.
- The scheduler sets the next review date after each graded attempt.
- Recall falls over time. The due list sorts by forgetting risk, riskiest first.
- Skipping a day loses nothing. The item stays due and feels more urgent.
- A review session opens with the due items named in the first message.
- Prepared review cards also exist. The frontend lists the waiting pile,
  then pins one card to the session when the learner picks it.
- Answering a pinned card grades it with no chat message written.
  The grade updates mastery and schedules the next review date.
  A pass pushes the next date out. A miss brings it much closer.
- Leaving without answering puts the card back. Nothing changes.

## Decisions to take into the real build

- Keep the centre column wide. Do not revive a side source panel.
- Keep one primary button per card. Secondary actions stay text links.
- Write every figure as text. Colour only reinforces the words.
- Gray out future objectives quietly. Do not explain them with lock words.
- Keep the gate tick on progress bars, with the score beside the bar.
- Keep keyboard choice in question cards. Show the keys on the card.
- Keep the stopping card. Sessions end by design, not by exhaustion.

## Real-session render (`session-real.html`)

- One continuous conversation, not five tabs. Scroll it like a chat.
- Source: `chat_history.db` and `mastery.sqlite3` under `/Users/raakeshkamal/deeptutor`.
- 38 real messages in their stored order: the west workspace objective, then the
  own-words objective later the same session.
- Your terminal pastes become a single dark command line, with the full output
  behind a closed disclosure.
- Letter answers show as a small chip, with the real grade beside it as a pill
  (0.50, 0.80, then gate cleared).
- The quiz card is shown as the session graded it: the correct option in green
  with a ✓ tag, your pick tagged, and the confidence plus mastery score below.
- Own-words answers get their own card: attempt number, the written text, and the
  real verdict (not yet, partly there, accepted) with its score.
- Every tutor turn carries its real record under the author line:
  "Done · 1m 3s · 1 tool call", the token count and cache hit rate where the
  store recorded them, and the tool names behind a disclosure.
- The question still waiting at the end of the session is one card with four
  parts and a single submit. Each part shows its real difficulty.
- Answer states are real, not decorative: submit stays disabled until every part
  has a sentence, then the card reports sending, a failed send with the empty
  part focused, or the sent state. Skipping says the objective stays due.
- Review cards switch between picking an option and writing in your own words.
  A pick is marked correct or wrong against the stored answer; a written answer
  records as ungraded, because a self-check never moves mastery.
- Each rail objective shows its state as a ring: closed and green when mastered,
  part-filled rust on the way, plain when untouched. A minimap on the rail edge
  tracks and jumps your position.
- Copy sits on every message, Edit only where you wrote the text, and branch
  arrows walk the four real attempts of the CMake answer.
- A theme button in the header switches between the paper palette and a warm
  dark one. It follows your system setting first, then remembers your choice.
- The cleared gate fires the shipped confetti once when it scrolls into view.
  Clicking the cleared pill replays it.
- The stored tutor text glues tool chatter onto the answer. The renderer cuts at
  that seam, so every message opens on the teaching sentence itself.
- Markdown renders properly: dark code cards with a language bar, table cards,
  headings, ordered lists, blockquotes, and inline code.

- The objective opens with the gate bar from the mockup: the real mastery
  (0.00 of 0.90), a tick at the gate, and how many more correct answers this
  objective actually needed (read off the real grade sequence, not guessed).
- Each grade then updates that bar in place: 0.50, 0.80, cleared.
- Under it sits the "Why this now" line, built from the stored state: the
  objective was new, and the last work on the path was the day before.

### Rebuilding

The confetti is a direct
port of `LevelUpCelebration.tsx` (same colours, cannons, drag and decay values).

The build sources live in `render/`. They resolve their own paths, so the working
directory does not matter.

```bash
cd mockups/frontend-redesign/render
uv run python build_chat.py                 # writes ../session-real.html
```

Files: `render/build_chat.py` (assembly), `render/render_lib.py` (markdown),
`render/chat.css` and `render/chat-extra.css` (styles), `render/ui.js`
(interactions), `render/confetti.js`. See `render/README.md` for the
data the build reads and the limits of what the stored data can show.
