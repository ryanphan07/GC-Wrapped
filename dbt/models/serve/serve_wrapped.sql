-- The Wrapped profiles serve mode may show: mart_member_wrapped (D123) for members whose consent
-- is yes. Columns are listed so that a new mart column is not served until it is added here.
-- thread_share is computed again here, over the rows served: the mart's also divides by the messages
-- of senders who said local, which would give their volume away.
select
    w.member_key,
    w.thread_id,
    w.member_name,
    w.messages_sent,
    w.messages_sent::double precision
    / sum(w.messages_sent) over (partition by w.thread_id) as thread_share,
    w.most_active_hour,
    w.most_active_weekday,
    w.median_reply_seconds,
    w.first_message_date,
    w.last_message_date,
    w.top_topic_1,
    w.top_topic_2,
    w.top_topic_3,
    w.positive_share,
    w.neutral_share,
    w.negative_share
from {{ ref('mart_member_wrapped') }} as w
where w.member_key in (
    select c.member_key from {{ ref('serve_counted_messages') }} as c where not c.is_others
)
