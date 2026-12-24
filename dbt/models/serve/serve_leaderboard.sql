-- agg_member_activity's leaderboard over serve mode's counted messages: one row per consent-yes
-- member (the "Others" grouping is empty, since no other sender is counted). Reactions count as in
-- D128: not on one's own message, and only between two counted senders.
with counted as (

    select * from {{ ref('serve_counted_messages') }}

),

members as (

    select distinct member_key, member_group from counted

),

reactions as (

    select
        c.thread_id,
        g.member_group as giver_group,
        c.member_group as author_group,
        r.emoji
    from {{ ref('fct_reactions') }} as r
    inner join counted as c on c.message_key = r.message_key
    inner join members as g on g.member_key = r.reactor_member_key
    where not r.is_self_reaction

),

top_given as (

    select distinct on (thread_id, giver_group) thread_id, giver_group as member_group, emoji
    from reactions
    group by thread_id, giver_group, emoji
    order by thread_id, giver_group, count(*) desc, emoji

),

top_received as (

    select distinct on (thread_id, author_group) thread_id, author_group as member_group, emoji
    from reactions
    group by thread_id, author_group, emoji
    order by thread_id, author_group, count(*) desc, emoji

),

stats as (

    select
        thread_id,
        member_group,
        min(shown_name) as member_name,
        bool_or(is_others) as is_others,
        count(*) as messages,
        sum(word_count) as words,
        percentile_cont(0.5) within group (order by reply_seconds) as median_reply_seconds,
        percentile_cont(0.9) within group (order by reply_seconds) as p90_reply_seconds
    from counted
    group by thread_id, member_group

)

select
    s.thread_id,
    s.member_name,
    s.is_others,
    s.messages,
    s.words,
    s.median_reply_seconds,
    s.p90_reply_seconds,
    g.emoji as top_reaction_given,
    r.emoji as top_reaction_received
from stats as s
left join top_given as g using (thread_id, member_group)
left join top_received as r using (thread_id, member_group)
