-- Allow a regular and a duress answer to the same question.
--
-- The duress answer is given as an extra answer to one of the questions
-- assigned to the profile, so a profile may hold two rows for that question:
-- the regular answer and the duress one. The primary key of the profiles
-- migration covered only the profile and the question, which refused every
-- profile with a duress answer. Adding the duress flag to the key still
-- allows at most one regular answer per question, and the partial unique
-- index of the duress migration still allows at most one duress answer per
-- profile. Both changes run in one statement, so the table is never left
-- without a primary key.

alter table public.profile_answers
    drop constraint profile_answers_pkey,
    add constraint profile_answers_pkey
        primary key (profile_id, question_id, is_duress);
