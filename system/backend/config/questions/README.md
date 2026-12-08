# Question pool

The personal questions asked at enrollment and at verification, in English (`en.yaml`) and Italian (`it.yaml`).

## Format

Each file is a YAML list of 50 entries:

```yaml
- id: q01
  text: What vegetable did you dislike most as a child?
```

- `id` goes from `q01` to `q50` and is the same in both files: `q07` is the same question in English and in Italian.
- User profiles store the ids of their questions, so an id is never renumbered, reused or removed. A question that has to change keeps its id only if its meaning, and so the answer, stays the same.
- The pool size must match `questions.pool_size` in `config/default.yaml`.

## Criteria

A question belongs in the pool only if its answer is:

- **Short**: one or two words, or a number, so that it is easy to say, to transcribe and to compare after normalization.
- **Stable over time**: the same today as in a year, so it is about the past or a lasting preference, not about the current phone, job or home.
- **Not findable on social media or public records**: no birthday, home town, school name, pet name or relatives' names.
- **Not easy to guess**: many possible answers, so no questions about seasons, months, days of the week, the weather or yes or no.
- **Not sensitive**: nothing about health, religion, politics, sexuality, money or family conflicts, and never a password or part of one.
- **Answerable by almost anyone**: the questions are assigned at random, so they must not assume a car, a pet, a sibling or a particular hobby.
- **Easy to say in both languages**: the meaning, and the expected answer, must stay the same in the Italian translation.
