-- The messages serve mode may count (local_ok, D128) and the name each sender may appear under:
-- their own only while their consent is yes (external_ok), else "Others" (D154). A view over the
-- eligibility view, so a revocation applies as soon as consent-load commits. No grant, no text.
select
    m.message_key,
    m.thread_id,
    m.member_key,
    m.session_id,
    m.sent_at_local,
    m.word_count,
    m.reply_seconds,
    case when e.external_ok then m.member_key else '' end as member_group,
    case when e.external_ok then m.sender_name else 'Others' end as shown_name,
    not e.external_ok as is_others
from {{ ref('fct_messages') }} as m
inner join {{ ref('fct_message_eligibility') }} as e on e.message_key = m.message_key
where e.local_ok
