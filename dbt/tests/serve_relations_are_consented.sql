-- Serve mode's views (D154), checked against the ledger itself rather than the eligibility view
-- they are built from: a name, a profile or a count only for consent yes.
-- Returns violating rows; the test passes when none come back.
with ledger as (

    select
        thread_id,
        sender_name,
        consent,
        {{ member_key('thread_id', 'sender_name') }} as member_key
    from {{ ref('stg_consent__sender_consent') }}

),

counted as (

    select m.thread_id, count(*) as messages
    from {{ ref('stg_instagram__messages') }} as m
    inner join ledger as l
        on l.thread_id = m.thread_id
        and l.sender_name = m.sender_name
    where l.consent = 'yes'
    group by m.thread_id

)

select 'serve_leaderboard name' as violation, b.thread_id as item
from {{ ref('serve_leaderboard') }} as b
where not b.is_others
    and not exists (
        select 1
        from ledger as l
        where l.thread_id = b.thread_id and l.sender_name = b.member_name and l.consent = 'yes'
    )

union all

select 'serve_leaderboard others name', thread_id
from {{ ref('serve_leaderboard') }}
where is_others and member_name <> 'Others'

union all

select 'serve_wrapped', w.member_key
from {{ ref('serve_wrapped') }} as w
where not exists (
    select 1 from ledger as l where l.member_key = w.member_key and l.consent = 'yes'
)

union all

-- A thread's shares are of the served members alone, so they add up to 1.
select 'serve_wrapped share', thread_id
from {{ ref('serve_wrapped') }}
group by thread_id
having abs(sum(thread_share) - 1) > 1e-6

union all

select 'serve_leaderboard count', thread_id
from (
    select thread_id, sum(messages) as messages
    from {{ ref('serve_leaderboard') }}
    group by thread_id
) as shown
full outer join counted using (thread_id)
where shown.messages is distinct from counted.messages

union all

select 'serve_thread count', thread_id
from {{ ref('serve_thread') }} as shown
full outer join counted using (thread_id)
where shown.messages is distinct from counted.messages

union all

-- A chat name must come from a counted sender's message in that same thread (D157).
select 'serve_thread title', shown.thread_id
from {{ ref('serve_thread') }} as shown
where shown.thread_title is not null
    and not exists (
        select 1
        from {{ ref('stg_instagram__messages') }} as m
        inner join ledger as l
            on l.thread_id = m.thread_id
            and l.sender_name = m.sender_name
        where m.thread_id = shown.thread_id
            and m.thread_title = shown.thread_title
            and l.consent = 'yes'
    )

union all

select 'serve_daily count', thread_id
from (
    select thread_id, sum(messages) as messages from {{ ref('serve_daily') }} group by thread_id
) as shown
full outer join counted using (thread_id)
where shown.messages is distinct from counted.messages

union all

select 'serve_hours count', thread_id
from (
    select thread_id, sum(messages) as messages from {{ ref('serve_hours') }} group by thread_id
) as shown
full outer join counted using (thread_id)
where shown.messages is distinct from counted.messages
