### Contract: G3.3 Decks and cards

URLs:

| Name | Method | Path | Auth | Flag | Permission / scope |
|---|---|---|---|---|---|
| `decks` | GET, POST | `/flashcards/` | login | `flashcards` | deck owner is `request.user` |
| `deck` | GET | `/flashcards/<deck_id>/` | login | `flashcards` | owner scoped |
| `deck_edit` | POST | `/flashcards/<deck_id>/edit/` | login | `flashcards` | owner scoped |
| `deck_delete` | POST | `/flashcards/<deck_id>/delete/` | login | `flashcards` | owner scoped; empty decks only |
| `card_create` | GET, POST | `/flashcards/<deck_id>/cards/new/` | login | `flashcards` | owner scoped |
| `card_edit` | GET, POST | `/flashcards/cards/<card_id>/edit/` | login | `flashcards` | owner scoped through deck |
| `card_suspend` | POST | `/flashcards/cards/<card_id>/suspend/` | login | `flashcards` | owner scoped through deck |
| `card_bury` | POST | `/flashcards/cards/<card_id>/bury/` | login | `flashcards` | owner scoped through deck |
| `card_delete` | POST | `/flashcards/cards/<card_id>/delete/` | login | `flashcards` | owner scoped through deck |
| `card_from_selection` | GET, POST | `/flashcards/cards/from-entry/<entry_id>/` | login | `flashcards` | live entry and deck must belong to user |

Context:

- `decks.html` -> `decks: QuerySet[Deck]`, `form: DeckForm`.
- `deck.html` -> `deck: Deck`, `cards: Page[Card]` (25 per page), source entry `unavailable` when trashed, `tags: QuerySet[Tag]`, state/tag filters.
- `card_form.html` -> `deck: Deck`, optional `card: Card`, `form: CardCreateForm | CardEditForm`, `is_edit: bool`.
- `card_from_selection.html` -> live owned `entry: Entry`, `form: CardFromSelectionForm`.
- Card Markdown is stored as source text; `front_html` and `back_html` are refreshed through `core.config.render_markdown()` on writes and are the only HTML rendered as safe.

Fragments: no partial endpoints. Forms use standard POST/redirect responses; `selection.js` only fills the normal form from the user's current text selection.

Forms:

- `DeckForm(name, topic)` trims the name and limits topic choices to live topics owned by the user.
- `CardCreateForm(kind, front_md, back_md)` requires both sides for basic cards; cloze cards parse `front_md` and create one row per distinct positive index. Repeated indices hide all same-index answers together. Other answers remain visible on the front; the back reveals every answer.
- `CardEditForm(front_md, back_md)` edits one generated card's two Markdown sides.
- `CardFromSelectionForm(deck, front_md, back_md)` validates the deck owner, source text and answer. The page contains a usable normal form prefilled with the full entry; selection enhancement replaces the front with selected text.
- Field errors appear next to fields; card-cap and delete-protection errors appear in the page alert region. Invalid POSTs return 422. Missing or foreign objects and a disabled flag return 404.

Events: none. Mutations use POST and CSRF; success messages follow redirects.

Audit: none for ordinary personal deck/card edits. Config seeds are owned by this migration and the flag/config admin paths retain their existing audit behavior.

Config: `flashcards` flag (seeded off); `decks.max_cards_per_deck` (5000); `srs.daily_new_cards` (20); `srs.daily_review_cap` (200). Daily review settings are stored here and are enforced by G3.4 at review time.

Errors: 404 for disabled feature, unknown/foreign deck/card, or non-owned/trashed source entry. 422 for invalid forms, malformed cloze markers, and a full deck. Deleting a non-empty deck redirects with an error and preserves every card.

Perf: deck list uses the owner index. Deck detail filters and paginates 25 cards per page, with source/tag data selected in bounded queries; target at most 7 queries per request.
