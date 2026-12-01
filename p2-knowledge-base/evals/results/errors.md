# Error analysis (retrieval stage)

PRELIMINARY: measured on AI-drafted labels that no human has reviewed.

Scope: real failures of the retrieval stage on `questions.jsonl`, structure chunking,
embedding model `intfloat/multilingual-e5-small`, reranker
`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, Postgres store. Source: the
`*-retrieval-structure-*.json` files in this folder (summary `20261201T143852Z-summary.json`).
A miss means no relevant chunk in the top 5 (the metric behind recall@5).

The retrieval analysis below was written before the answer stage could run. The answer stage
ran later the same day; its reading is in the next section. The conflict rows further down
are the retrieval side of the same problem: when the law chunk is not retrieved, the model
cannot cite the law at all.

## Answer stage (added after the LLM run)

Run `20261201T155527Z`, model `claude-haiku-5-5`, 360 answers (60 questions, six
configurations), US$ 0.16 in total. Figures for the best retrieval configuration
(structure chunks, hybrid + rerank), from
`20261201T155527Z-answer-structure-hybrid-rerank.json`:

| Measure | Value | Reading |
| --- | --- | --- |
| Correct abstention | 10 of 10 | No unanswerable question was answered. |
| False abstention | 6 of 50 (12%) | q002, q017, q020, q023, q030, q033: all about the law, all answerable. |
| Citation validity | 100% | Every quote kept in an answer is verbatim in the cited chunk. The check drops the rest. |
| Conflict flagged | 5 of 10 | q001, q003, q005, q006, q007 flagged; q002, q004, q008, q009, q010 not. |
| Cost | US$ 0.43 per 1,000 questions | |
| Latency p50 / p95 | 2.3 s / 6.0 s | Retrieval is about 0.2 s of that. |

What this says:

- **The system never invents an answer, and pays for it by abstaining too often.** Twelve
  percent of answerable questions get "I don't know". Five of the six are questions the law
  answers. Whether the right chunk was retrieved for each was not checked here; it was checked
  afterwards, see "Follow-up: diagnosis and the law quota" at the end of this file.
- **The conflict rule works half the time.** It is the reason the project exists, and five
  of ten conflicts go unflagged. Four of those five (q004, q008, q009, q010) are the same
  questions where retrieval ranked the store policy above the law (see below). The fifth,
  q002, was an abstention. So the weak point is retrieval on conflict questions, not the
  model's reading: when both sources reach the model, it flags the conflict.
- **Structure-aware chunks keep citations exact.** Fixed-size chunks drop citation validity
  to 98.6%, because a quote can straddle two chunks.

Five answers failed outright in other configurations (q009, q011, q014 in structure/vector;
q023, q039 in fixed/hybrid): the model's JSON was cut off and the shared LLM layer did not
turn that into a retry. That bug was fixed in `vh_core` during the same session, after this
run had started, so those five are counted as errors here.

Not measured: faithfulness and answer relevancy (Ragas was removed, not wired), and any
judgement of whether the answers are legally right. Citation validity says the quote exists,
not that the conclusion follows from it.

Each cause was checked by looking at the retrieved chunks and at the text of the reference chunk.

| Question | System | What went wrong | Verified cause |
| --- | --- | --- | --- |
| q004 (conflict: refund or only store credit after withdrawal) | vector, hybrid, hybrid+rerank | Reference `CDC Art. 49` missing from the top 5; the top 5 are all store-policy chunks ("2. Forma do reembolso por desistência", "5. Frete na desistência"...). | The text of Art. 49 contains none of `dinheiro`, `reembolso`, `vale`, `frete`; the question's words (`dinheiro de volta`, `vale-troca`) match the policy chunk about refunds literally. The law says "valores ... pagos, a qualquer título", a paraphrase the embedding and the keyword search do not bridge. |
| q009 (who pays return freight on withdrawal) | hybrid, hybrid+rerank (vector has it at rank 5) | `CDC Art. 49` missing from the top 5 for hybrid and hybrid+rerank; two policy freight chunks and a refund chunk take the slots. | Art. 49 has no `frete`; the statute only says "a qualquer título". Keyword search adds more policy chunks, pushing Art. 49 out. This is the dataset's own known interpretive conflict (C5). |
| q008 (can the store refuse a defect claim after 30 days) | hybrid, hybrid+rerank (vector has Art. 26 at rank 5) | `CDC Art. 26` missing; top 5 are "5. Produto com defeito", FAQ "6. Meu produto chegou com defeito", "3. Prazo de conserto"... | Art. 26 writes `trinta dias` / `noventa dias` in words; the question says `30 dias`, which the policy and FAQ chunks contain as digits (FAQ line "O prazo para avisar a loja sobre defeito é de 30 dias corridos"). The lexical side prefers the policy. |
| q010 (FAQ says 30 days for defects, valid for any product?) | hybrid+rerank (vector and hybrid have Art. 26 in the top 5) | `CDC Art. 26` missing after reranking. | Same cause as q008, and the reranker makes it worse: it scores `search_text` against the question and ranks the policy and FAQ chunks that repeat "30 dias" above Art. 26. Reranking helped overall (0.84 to 0.92) but hurts here. |
| q037 (must the site show freight separately from the price) | vector, hybrid | `Decreto 7.962 Art. 2` missing; vector returns only policy/FAQ freight chunks. | Art. 2 has no `frete` (it speaks of `despesas`). The question is dominated by the word `frete`, which only the store documents contain. The reranker recovers it (rank 3). |
| q024 (reversal of the burden of proof) | vector, hybrid | `CDC Art. 6` missing; top 5 are Art. 51, 38, 84, 57, 104-A. | Art. 38 and Art. 51 also contain `ônus da prova` (Art. 51 also `inversão`), so they are legitimate-looking matches. Art. 6 is 1677 characters covering many rights, which probably dilutes its embedding (not tested). The reranker recovers it (rank 2). |
| q025 (can the store send a product nobody ordered) | vector | `CDC Art. 39` missing; the top 5 are delivery, cancellation and defect policy chunks. | The question is phrased in everyday words (`enviar um produto`, `sem que ele tenha pedido`); Art. 39 is a list of many abusive practices, so the relevant item is a small part of the chunk. Hybrid and rerank recover it. |

Pattern: **in the conflict questions the store policy wins retrieval over the law** (q004, q008,
q009, q010), because policies are written in the customer's vocabulary and the statute in legal
vocabulary. This is exactly where the law-over-policy rule matters, and it is where the model
is most likely to receive only the policy as context.

## Relevance gate: unanswerable questions that pass

With the calibrated threshold 0.85 (see ADR 0004) 3 of 10 unanswerable questions are blocked
for structure chunking and 4 of 10 for fixed; the rest reach the LLM. Top-5 chunks of the ones
that pass (structure, hybrid+rerank):

- q059 (CNPJ of the store): the "Política de Garantia" and "Política de Reembolso" intro chunks.
- q056 (does the store sell used products): "Garantia legal e garantia contratual" and the
  "Política de Frete e Entrega" intro.
- q057 (shipping abroad): "1. Prazo de entrega", `CDC Art. 49`, "3. Rastreamento".
- q052 (loyalty program): "Política de Frete e Entrega", "Introdução", "Garantia legal".

Cause: the e5 model gives generic policy chunks a cosine of 0.85 to 0.89 to any store-related
question, whether or not the topic is covered, so a similarity gate cannot catch these. They have
to be caught by the model's abstention, which was not measured.

## Follow-up: diagnosis and the law quota

Every figure here is PRELIMINARY (AI-drafted, unreviewed labels). The change below was designed
from the errors above, on the same 60 questions it is measured on, so it is tuned on the test
set. Details and the sweep: [ADR 0005](../../docs/adr/0005-law-quota-in-top-k.md).

**Conflict misses q004, q008, q009, q010.** The law chunk was among the 20 candidates every
time: reference rank after reranking 6, 7, 8 and 6 (vector rank 6, 5, 5, 5; fused rank 8, 6, 13,
4). Cause: a cut at rank 5 with same-topic policy chunks ranked above the statute, with cosines
within 0.03 of each other. The law never reached the model. Fix: `hybrid+rerank+law-quota`
(at least one law chunk in the final top 5). Retrieval-only recall@5 on answerable questions:
0.920 to 1.000 (conflict 6 of 10 to 10 of 10; law 29 of 29 and policy 11 of 11 unchanged).

**False abstentions q002, q017, q020, q023, q030, q033.** Not the relevance gate (all six passed
it, best cosine 0.871 to 0.884 against 0.85) and not retrieval (the reference was in the top 5
for all six). The recorded reason was `no_valid_citation` with zero quotes. A re-run of the six
with the real model (6 calls) showed the model answering correctly with the right article and
leaving `used` empty in four (q017, q020, q023, q033); in q002 and q030 it filled `used` this
time, so the failure is intermittent. Cause: the model does not always honour the "return a
quote for every excerpt" contract; the code discards what it cannot verify, as designed.

**After the change** (run `20261201T160820Z`, structure, 60 calls, US$ 0.029; old result file
reused, not re-run):

| Measure | hybrid+rerank | hybrid+rerank+law-quota |
| --- | --- | --- |
| recall@5 | 0.920 | 1.000 |
| conflict flagged | 5 of 10 | 8 of 9 answered (q009 failed to parse) |
| false abstention | 6 of 50 | 5 of 49 |
| citation validity | 1.000 | 0.989 |

- Flagged now: q002, q004, q008, q010 (plus the four that were flagged before and still are).
  q007 was flagged before and abstained now, with zero quotes.
- q009 returned model output that could not be parsed (`LLMOutputError`); it is an error in the
  result file, so its conflict flag is unknown. Counting it as a miss, the rate is 8 of 10.
- False abstention is **not improved in any way that is distinguishable from noise**. The six old
  cases dropped to one (q020), and four answerable questions that were answered before were
  abstained this time (q007, q018, q037, q045), each again with zero quotes. The prompt line
  added for it (rule 3: `used` is never empty when `abstain=false`) did not remove the cause. A
  real fix is in code (one retry when `abstain=false` and `used` is empty), not done, not
  measured.
- The quota and the prompt line were measured together; only the retrieval effect can be read
  alone (the retrieval-only numbers above).
- Two questions not labelled as conflicts (q014, q046) also got a `conflict_note` in this run.
  The metric counts only conflict questions, so these false flags are not in the table; whether
  the old run had any was not checked. Review them when the labels are reviewed.
- Not measured: whether the law chunk displaces useful policy text for questions outside these
  60. The sweep shows no loss here (policy 11 of 11).

## 2026-12-01, in-code retry for answers without a quote

PRELIMINARY: measured on AI-drafted labels that no human has reviewed. **Tuned on the same 60
questions**: the cause was found on them, the fix was written after seeing the failures, and it
is measured on them again. Treat the gain as a hypothesis for a reviewed, held-out set. One run
each, no repeats.

Change (`answering/service.py`): when the model's answer has `abstain=false` and no quote
survives verification, the call is repeated once with the same context and an added instruction
to return the quotes it used (`RETRY_INSTRUCTION`). If the second answer still has no valid quote
it abstains as before; if it abstains itself, that is recorded as `model_abstained`. The retry
adds its cost and latency to the answer and is visible per answer (`llm_calls`, `retried` in
the diagnostics and in each result's `meta`). Tests first: `tests/test_answering.py`.

Measured with the real model (`claude-haiku-5-5`), structure chunks, `hybrid+rerank+law-quota`,
answer stage only, 60 calls plus retries, US$ 0.031. Before is run `20261201T160820Z`, after is
run `20261201T163202Z` (both the `*-answer-structure-hybrid-rerank-law-quota.json` file):

| Measure | Before | After |
| --- | --- | --- |
| false abstention | 0.102 (5 of 49 answered) | 0.020 (1 of 49: q020) |
| correct abstention | 1.000 (10 of 10) | 1.000 (10 of 10) |
| conflict flagged | 0.889 (8 of 9 answered; q009 unparseable) | 0.900 (9 of 10; q009 answered, not flagged) |
| citation validity | 0.989 | 1.000 |
| cost per 1,000 questions | US$ 0.476 | US$ 0.509 |
| latency p50 / p95 | 2.41 s / 6.34 s | 2.91 s / 5.81 s |
| errors | 1 (q009) | 1 (q045, unparseable output) |
| questions retried | 0 | 8 |

- The retry fired on q007, q012, q018, q020, q030, q035, q037 and q039. It recovered seven of
  them (all but q020, whose retry still had no valid quote). Four of the eight (q012, q030, q035,
  q039) were answered with quotes in the earlier run, which confirms the failure is intermittent
  and not tied to particular questions.
- Cost rose about 7% (the retry is a second call on 8 of 60 questions). The p50 moved from 2.41
  to 2.91 s and p95 fell; with one run each the latency difference is within noise and should not
  be read as an effect.
- q009 and q045 each failed once on unparseable model output; the error moved between questions,
  so it is intermittent too. The false abstention rate is over answers that returned (49 each).
  Counting the errored question as an abstention in both runs, it is 6 of 50 before and 2 of 50
  after.
- q014 and q046 again got a `conflict_note` although they are not labelled as conflicts; the
  conflict metric ignores them and they are still to be reviewed with the labels.
- Not measured: whether a retry ever changes an answer that was already correct, and any run
  with another model.
