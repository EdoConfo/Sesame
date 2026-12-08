-- At most one duress answer per profile.
--
-- Enrollment stores a single duress answer and verification raises the
-- silent alarm when that one answer is given. Two duress answers for the same
-- profile would change which answers trigger the alarm, so the database
-- refuses them instead of relying on enrollment alone. The index is partial:
-- normal answers are not covered, and a profile may have any number of them.

create unique index profile_answers_one_duress_per_profile_idx
    on public.profile_answers (profile_id)
    where is_duress;
