-- Drop the duress answers: one answer per question and profile.
--
-- Coercion is now signalled by giving every answer wrong on purpose with a
-- matching voice, so no profile has a duress answer any more. The duress rows
-- are deleted first: they are extra answers to questions that also have a
-- regular answer, so every profile keeps all its regular answers, and the
-- restored primary key finds at most one row per question.
--
-- Row Level Security and the grants of the profiles migration are left as
-- they are: the table stays readable and writable only by the service role.

delete from public.profile_answers
where is_duress;

drop index public.profile_answers_one_duress_per_profile_idx;

-- One statement, so the table is never left without a primary key.
alter table public.profile_answers
    drop constraint profile_answers_pkey,
    add constraint profile_answers_pkey primary key (profile_id, question_id),
    drop column is_duress;
