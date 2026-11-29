-- Active links of members who may still be served (D154): a revoked link, or a member whose
-- consent is no longer yes, has no row, before any consent-prune.
select
    l.link_id,
    l.token_sha256,
    l.member_key,
    w.thread_id
from {{ source('serve', 'links') }} as l
inner join {{ ref('serve_wrapped') }} as w on w.member_key = l.member_key
where l.revoked_at is null
