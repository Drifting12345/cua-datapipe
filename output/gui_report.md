# MyPCBench GUI operation review

This is an evidence-labelled addition to the API graph, not a complete UI catalog.

- Selected episodes with trajectory files: 320
- Simple GUI actions seen: 7903
- Literal actions parsed: 7862
- Frequent raw actions: click 3576, scroll 1551, press 925, typewrite 610, hotkey 542
- Coordinate clicks paired with before/after images: 3622
- Visual candidate clusters: 2054; cross-app groups split by OCR: 27
- Browser navigation sequences: 117
- Screenshot-reviewed actions: 9
- Visual click clusters reviewed: 25; reviewed before/after pairs: 50
- Remaining clicks in those clusters are candidates only: 133
- GUI nodes: 50 ({'pinned_vm_state_verified': 1, 'trajectory_action_pattern': 17, 'trajectory_screenshot_reviewed': 32})

## Reviewed semantic operations

- `gui:cheskepdia:open_booking` — Open a booking detail page (full-glm53flash-claude-20261027/retrieval-f002)
- `gui:cheskepdia:open_trips_page` — Open the trips and bookings page (full-glm53flash-claude-20261027/cua_only-f012)
- `gui:dinoco_airlines:confirm_reservation_cancellation` — Confirm flight cancellation; visible cancellation banner only (full-glm53flash-claude-20261027/hard_app-f001)
- `gui:dinoco_airlines:issue_boarding_pass` — Issue a boarding pass; visible check-in confirmation only (full-glm53flash-claude-20261027/cua_only-f001)
- `gui:hangrydash:open_orders_page` — Open the orders page (full-glm53flash-claude-20261027/cua_only-f022)
- `gui:hoolicalendar:open_delete_event_confirmation` — Open the event deletion confirmation (full-glm53flash-claude-20261027/situated_action-f008)
- `gui:hoolicalendar:open_event_form` — Open the new event form (full-kimik3-max-tensoris-20261120/hard_app-f034)
- `gui:hoolichat:open_chat_search` — Open chat search controls (full-glm53flash-claude-20261027/contradiction-f017)
- `gui:hoolichat:send_chat_message` — Send a message in a chat (full-glm53flash-claude-20261027/situated_action-f021)
- `gui:hoolimail:close_draft_window` — Close the draft compose window (full-glm53flash-claude-20261027/situated_action-f040)
- `gui:hoolimail:open_compose_window` — Open a new message compose window (full-glm53flash-claude-20261027/cua_only-f015)
- `gui:hoolimail:open_draft` — Open a draft in the compose window (full-glm53flash-claude-20261027/situated_action-f040)
- `gui:hoolimail:open_drafts_folder` — Open the Drafts folder (full-glm53flash-claude-20261027/situated_action-f040)
- `gui:hoolimail:return_to_search_results` — Return from a mail thread to search results (full-glm53flash-claude-20261027/cua_only-f006)
- `gui:hoolishop:confirm_order` — Confirm an order; visible placed-order page only (full-glm53flash-claude-20261027/hard_app-f019)
- `gui:hoolishop:open_checkout_review` — Open the order review dialog from the cart (full-glm53flash-claude-20261027/hard_app-f019)
- `gui:hoolishop:set_review_rating` — Select the product review star rating (full-glm53flash-claude-20261027/hard_app-f019)
- `gui:hooliwork:send_channel_message` — Send a message to a channel (full-glm53flash-claude-20261027/situated_action-f004)
- `gui:kwik_e_mart:open_cart_drawer` — Open the shopping cart drawer (full-glm53flash-claude-20261027/situated_action-f018)
- `gui:kwik_e_mart:run_product_search` — Run a product search (full-glm53flash-claude-20261027/situated_action-f018)
- `gui:libreoffice_writer:focus_save_as_filename` — Focus the filename field in the Save As dialog (full-qwen38max-tensoris-20261031/aggregation-f002)
- `gui:libreoffice_writer:insert_document_text` — Insert text into a Writer document (full-glm53flash-claude-20261027/retrieval-f033)
- `gui:libreoffice_writer:open_save_as_dialog` — Open the Save As dialog for a Writer document (full-glm53flash-claude-20261027/retrieval-f033)
- `gui:libreoffice_writer:save_document` — Save a Writer document (full-glm53flash-claude-20261027/retrieval-f033)
- `gui:oddsmarket:open_markets_page` — Open the markets page (full-glm53flash-claude-20261027/situated_action-f016)
- `gui:oddsmarket:open_portfolio_page` — Open the portfolio page (full-glm53flash-claude-20261027/retrieval-f017)
- `gui:oddsmarket:open_watchlist_page` — Open the watchlist page (full-glm53flash-claude-20261027/situated_action-f016)
- `gui:sprintboard:open_board_view` — Open the SprintBoard board view (full-glm53flash-claude-20261027/cua_only-f017)
- `gui:sprintboard:open_cycles_page` — Open the cycles page (full-glm53flash-claude-20261027/hard_app-f025)
- `gui:sprintboard:select_project_board` — Select a project board from the sidebar (full-glm53flash-claude-20261027/cua_only-f003)
- `gui:sprintboard:submit_issue_changes` — Press Save changes on an issue form; persistence unverified (full-glm53flash-claude-20261027/cua_only-f017)
- `gui:tablefind:open_saved_lists` — Open saved restaurant lists (full-glm53flash-claude-20261027/contradiction-f015)

## Pinned VM result

- `gui:hoolimail:create_draft` created a draft in one clean VM; 12 read-only checks passed. This is image-specific pilot evidence.
- New send/save VM check could not start: sandbox create returned HTTP 429 `QUOTA_EXCEEDED`; project CPU 4604/4604 used. No new send or SprintBoard save state is claimed.

## Interpretation

- `open_app_page` records a UI navigation attempt, not successful loading.
- Screenshot review establishes visible UI transitions; it does not establish durable state changes. The SprintBoard Save changes node means the button was pressed only.
- Complex Qwen code, arbitrary clicks, typed content, and screenshots without a reviewed action are not assigned business semantics.
- GUI sequence edges show observed order only, not required dependencies.
