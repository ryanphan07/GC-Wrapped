select
    thread_id,
    sent_at_local::date as activity_date,
    count(*) as messages
from {{ ref('serve_counted_messages') }}
group by thread_id, sent_at_local::date
