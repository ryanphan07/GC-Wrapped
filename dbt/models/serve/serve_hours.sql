select
    thread_id,
    extract(hour from sent_at_local)::int as hour_of_day,
    count(*) as messages
from {{ ref('serve_counted_messages') }}
group by thread_id, extract(hour from sent_at_local)::int
