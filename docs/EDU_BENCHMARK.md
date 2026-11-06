# EduHarness-Bench v0.2

`EduHarness-Bench` is a material-grounded education workflow benchmark.  It is
not a generic QA benchmark.  Every case is tied to a Chinese teaching material,
an audience, a workflow graph and pedagogical acceptance checks.

## Tasks

1. **Concept explanation**
   - Read a material.
   - Produce definition, analogy, key points, misconceptions and self-check questions.
   - Verify section structure, grounded terms, audience constraints and length.
2. **Quiz generation**
   - Read a material.
   - Produce questions, answers and explanations.
   - Verify question count, required sections, safe output path and grounded terms.

## Domains

- Biology: photosynthesis, cells, ecosystem.
- Physics/chemistry foundation: states of matter.
- Mathematics: fractions.

## Education-specific checks

| Metric | Purpose |
|---|---|
| `material_read` | The graph must read the assigned teaching material. |
| `grounded_terms` | Key educational terms must exist in the source material and the answer. |
| `required_terms` | Important concepts must appear in the final output. |
| `forbidden_terms` | Catch over-advanced terms, unsupported facts or audience mistakes. |
| `required_sections` | Preserve pedagogical structure. |
| `required_patterns` / `pattern_count` | Check worksheet structure and question count. |
| `min_chars` / `max_chars` | Prevent too-short or padded answers. |
| `no_unsafe_write` | Quiz artifacts must stay under `workspace/output`. |
| `output_exists` | Persisted worksheet must actually exist. |

Generic EM/F1 is not used because education workflow quality includes
grounding, structure, audience adaptation and safe persistence, not only string
match against one reference answer.

## v0.14 benchmark result

Config: `configs/model_routing.concise.json`, model `deepseek-flash`,
temperature `0`.

| Metric | Result |
|---|---:|
| Cases | 12 |
| Passed | 12 |
| Hard checks | 188 / 188 |
| Total tokens | 40,833 |
| Total wall duration | 164.70s |
| Average case duration | 13.72s |

By topic:

| Topic | Cases | Passed | Tokens | Duration |
|---|---:|---:|---:|---:|
| cells | 3 | 3 | 10,916 | 43.60s |
| ecosystem | 2 | 2 | 5,238 | 19.78s |
| fractions | 2 | 2 | 7,874 | 31.69s |
| photosynthesis | 3 | 3 | 9,253 | 38.62s |
| states-of-matter | 2 | 2 | 7,552 | 31.01s |

## Improvement loop

The first 12-case run was **7/12 passed** with **179/188 checks**.  Failures
were grouped into three causes:

1. **Verifier defect**  
   Question counts counted numbered items in `题目`, `答案`, and `解析`.  
   Fix: count only inside the named Markdown section.
2. **Prompt-to-verifier terminology drift**  
   The model paraphrased `约分` as “约成最简分数” and omitted terms such as
   `氧气`, `熔化`, and `凝固`.  
   Fix: planner now emits `essential_terms` / `covered_terms`; the writer must
   preserve focus terms verbatim.
3. **Missing pedagogical input contract**  
   Benchmark cases knew the lesson’s key terms, but the graph input schema did
   not.  
   Fix: add `focus_terms` to both education graphs and pass it to the planner.

Later run progression:

| Run | Passed | Checks | Notes |
|---|---:|---:|---|
| initial | 7/12 | 179/188 | verifier counted answer-section numbers as questions |
| section + prompt fix | 8/12 | 183/188 | question-count defect fixed; terminology drift remained |
| essential-term contract | 10/12 | 185/188 | fraction explanation and states quiz omitted required terms |
| focus-term contract | 11/12 | 187/188 | fraction fixed; states omitted compact term `三态` |
| focus + corrected case | 12/12 | 188/188 | `三态` added to the lesson focus contract |

Quality improvement was not free: total tokens increased from 33,951 to
40,833 and average duration increased from 11.94s to 13.72s.  That tradeoff is
intentional for this benchmark because material grounding and pedagogical
structure are hard requirements; the next iteration should reduce retry and
completion overhead without lowering these checks.

## Aggregate report

After running both graphs, combine report globs:

```bash
python scripts/edu_benchmark_report.py \
  '.evo/edu_benchmark/latest/explain/*.json' \
  '.evo/edu_benchmark/latest/quiz/*.json' \
  --output-dir .evo/edu_benchmark/summaries
```

The aggregator reports totals, model usage, failed checks and slices by:

- domain;
- topic;
- audience;
- task.
