// ---
// id: check_notice_of_card
// title: Every notice is one channel's delivery of one card, and says how it went
// description: >
//   A notice (barid.live.notices) tells the facility team about one card that needs a person,
//   by one channel. It is NOTICE_OF exactly one card and its id is N-<card>-<channel>, so the
//   key allows one notice per card and channel and a second can never be sent; its channel is
//   file or webhook; its state is pending, sent (with sent_at) or failed (with its error).
//   Returns violations; zero rows means pass.
// returns:
//   notice: The notice's id.
//   problem: What is wrong with it.
// ---
MATCH (n:Notice)
OPTIONAL MATCH (n)-[:NOTICE_OF]->(c:InboxItem)
WITH n, collect(c.id) AS cards
WITH n, CASE
  WHEN size(cards) <> 1 THEN 'a notice of ' + toString(size(cards)) + ' cards, not one'
  WHEN NOT n.channel IN ['file', 'webhook'] THEN 'no such channel: ' + n.channel
  WHEN n.id <> 'N-' + cards[0] + '-' + n.channel THEN 'its id is not N-<card>-<channel>'
  WHEN NOT n.state IN ['pending', 'sent', 'failed'] THEN 'no such state: ' + n.state
  WHEN n.state = 'sent' AND n.sent_at IS NULL THEN 'sent, with no sent_at'
  WHEN n.state = 'failed' AND n.error IS NULL THEN 'failed, with no error'
END AS problem
WHERE problem IS NOT NULL
RETURN n.id AS notice, problem
ORDER BY notice
LIMIT 100
