# Error analysis: keyword baseline

**PRELIMINARY: measured on AI-drafted labels that no human has reviewed.**
Run of 2026-12-01 on the 200 real complaints in `gold.jsonl`
(`keyword.json`). This analysis was written by the same assistant that drafted
the labels, so read it as a first pass, not as an independent review. The
generated `errors.md` next to this file lists the raw cases and is overwritten
on every run; this file is not.

## Where the baseline fails

Macro F1 is 0.569. The per-reason F1 says where: `late_delivery` 0.735 and
`wrong_or_defective` 0.737 are workable, `not_received` 0.589 and `billing`
0.533 are not, and `other` 0.250 is close to noise.

The confusion matrix shows three patterns, all on `not_received`, the largest
class (89 of 200):

| Gold | Predicted | Cases | What happens |
| --- | --- | --- | --- |
| `not_received` | `billing` | 19 | The customer says the item did not arrive **and** mentions the charge, the invoice or a refund. A money word wins. |
| `not_received` | `other` | 17 | Non-delivery is said without the expected words: "cadê meu produto", "estou esperando", "nem a nota foi emitida". |
| `not_received` | `late_delivery` | 11 | "Ainda não recebi e o prazo venceu": a deadline word wins over the fact that nothing arrived. |
| `wrong_or_defective` | `other` | 13 | Defects described in the customer's own words ("veio impenada", "não encaixa") instead of "defeito" or "quebrado". |

## The ten listed errors, one by one

1. *Bought two, received one, charged for two.* Predicted `billing`. Two
   problems in one sentence; the keyword for the charge comes last and wins.
   The draft label itself notes this row could be `billing`.
2. *"Não chegou dentro do prazo informado."* Predicted `not_received`, gold
   `late_delivery`. **This is a label problem as much as a system problem**:
   the sentence does not say whether the item arrived. The draft note flags it.
3. *"Cadeee meu produtool."* Predicted `other`. Misspelling and slang: no
   keyword matches.
4. *"Veio faltando uma cadeira."* Predicted `wrong_or_defective`. The word
   "faltando" is treated as a defect. The labelling convention says a missing
   whole unit is `not_received`, a missing part is a defect; a keyword cannot
   tell a chair from a screw.
5. *Order cancelled by the store, wants the money back.* Predicted
   `not_received`, gold `billing`. The convention puts "cancelled, only the
   money is pending" under billing. Debatable, and flagged in the draft.
6. *"Estou esperando o produto até semana que vem."* Predicted `other`.
   Non-delivery expressed as waiting; nothing matches.
7. *"Passou dos dias previstos."* Predicted `other`. "Dias previstos" is not in
   the delay vocabulary.
8. *"Durante todo o prazo, nem a nota foi emitida."* Predicted `other`. The
   customer describes the cause (never invoiced), not the symptom.
9. *"Quero meu produto ou estorno!"* Predicted `billing`. "Estorno" wins,
   although the underlying problem is the missing product.
10. *Slow delivery and a defect.* Predicted `late_delivery`. Two reasons; the
    first one mentioned wins, the label picked the defect.

## What this says about the task

- About a third of the errors are complaints with **two reasons**. The schema
  forces one. Either the label set needs a primary/secondary reason, or the
  guideline needs a rule for which one wins. That is a decision for the
  reviewer, and it will move every system's score.
- Rows 2 and 5 are **label ambiguities**, not clear system errors. They should
  be the first ones reviewed.
- The remaining errors are vocabulary: paraphrase, slang and misspelling. This
  is the part a language model is expected to fix, and the part the LLM rows
  of the table will measure once they run.

## Not measured

The two LLM systems have not run: the Anthropic account had no credit on
2026-12-01. Nothing here says how they compare with the baseline.
