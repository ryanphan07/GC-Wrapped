-- The messages serve mode may count: only those of senders whose consent is yes (external_ok). A
-- sender who said local is in no serve count, so no "Others" total can stand for one person. A view
-- over the eligibility view, so a revocation applies as soon as consent-load commits. The "Others"
-- columns are constant under this filter. No grant, no text.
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
where e.external_ok
