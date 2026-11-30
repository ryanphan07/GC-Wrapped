select
    thread_id,
    count(*) as messages,
    count(distinct member_key) as members,
    count(distinct session_id) as sessions,
    percentile_cont(0.5) within group (order by reply_seconds) as median_reply_seconds
from {{ ref('serve_counted_messages') }}
group by thread_id
