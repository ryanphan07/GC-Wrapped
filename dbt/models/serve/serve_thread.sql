-- thread_title is the chat's name as the pages show it (D157): the one on the thread's newest counted
-- message that has one, so a renamed chat shows its latest loaded name and nothing is read from an
-- excluded sender's rows (D128). It is chat data: render it as plain text only.
with totals as (

    select
        thread_id,
        count(*) as messages,
        count(distinct member_key) as members,
        count(distinct session_id) as sessions,
        percentile_cont(0.5) within group (order by reply_seconds) as median_reply_seconds
    from {{ ref('serve_counted_messages') }}
    group by thread_id

)

select
    totals.*,
    chat.thread_title
from totals
left join lateral (

    select m.thread_title
    from {{ ref('serve_counted_messages') }} as c
    inner join {{ ref('stg_instagram__messages') }} as m on m.message_key = c.message_key
    where c.thread_id = totals.thread_id and m.thread_title ~ '\S'
    order by m.sent_at desc, m.message_key asc
    limit 1

) as chat on true
