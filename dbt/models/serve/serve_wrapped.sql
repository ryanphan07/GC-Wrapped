-- The Wrapped profiles serve mode may show: mart_member_wrapped (D123) for members whose consent
-- is yes. Columns are listed so that a new mart column is not served until it is added here.
select
    w.member_key,
    w.thread_id,
    w.member_name,
    w.messages_sent,
    w.thread_share,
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
