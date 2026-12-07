// ---
// id: web_card_notices
// title: Who was told about a card, by which channel, when, and how it went
// description: >
//   The notices the live twin sent about one card that needed a person (barid.live.notices):
//   one row per channel, the notices file first. posted_at is the twin's clock when it posted the
//   card (event time); sent_at is when the receiver had it (wall time). A webhook names only its
//   receiver's origin. No row for a card no notice went out for: one a note kept quiet, one from
//   a committed store, or one the live twin never posted.
// params:
//   card:
//     type: string
//     description: Card id (C-...).
// returns:
//   notice: Notice id (N-<card>-<channel>).
//   channel: file (the notices file in the live working folder) or webhook.
//   receiver: The file's name, or the webhook's scheme, host and port.
//   state: pending, sent or failed.
//   posted_at: When the twin posted the card, as its clock read (ISO 8601).
//   sent_at: When the receiver had it (ISO 8601, UTC), or null.
//   attempts: Attempts so far.
//   error: Why the last attempt failed, or null.
//   body: The notice as it was sent, word for word (one JSON object; its text is the line a chat
//     tool shows).
// ---
MATCH (c:InboxItem {id: $card})<-[:NOTICE_OF]-(n:Notice)
RETURN n.id AS notice,
       n.channel AS channel,
       n.receiver AS receiver,
       n.state AS state,
       toString(n.posted_at) AS posted_at,
       toString(n.sent_at) AS sent_at,
       n.attempts AS attempts,
       n.error AS error,
       n.body_json AS body
ORDER BY channel, notice
LIMIT 10
