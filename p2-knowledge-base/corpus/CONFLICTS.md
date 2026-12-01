# Deliberate conflicts between policy and law

The internal policies in this corpus are synthetic (Varejo Horizonte is a fictional client).
They contain the conflicts below **on purpose**, so the eval can check the conflict rule:
when policy and law diverge, the answer follows the law and `conflict_note` says so.

Every quoted line is checked verbatim against the corpus text by
`tests/test_corpus.py::test_conflict_quotes_are_verbatim_in_corpus`. The law quotes come from
the text fetched from planalto.gov.br (`corpus/law/`), not from memory.

Line format (machine-checked): `- **Policy|Law** `doc_id` location: "quote"`.

## C1. Withdrawal window for online purchases: 3 days vs 7 days

- **Policy** `politica-troca` 2. Desistência de compra feita pela internet: "pode desistir da compra em até 3 dias corridos após o recebimento do produto"
- **Law** `cdc` Art. 49: "O consumidor pode desistir do contrato, no prazo de 7 dias a contar de sua assinatura ou do ato de recebimento do produto ou serviço"

The policy gives 3 days, the statute gives 7. The statute prevails. The FAQ (item 1) repeats the 3-day window.

## C2. Form of the refund after withdrawal: store credit vs money back

- **Policy** `politica-reembolso` 2. Forma do reembolso por desistência: "o valor é devolvido em vale-troca com validade de 12 meses"
- **Law** `cdc` Art. 49: "os valores eventualmente pagos, a qualquer título, durante o prazo de reflexão, serão devolvidos, de imediato, monetariamente atualizados"
- **Law** `decreto-7962` Art. 5: "seja efetivado o estorno do valor, caso o lançamento na fatura já tenha sido realizado"

The policy replaces the refund with store credit; the statute and the decree speak of returning the amounts paid and reversing the card charge.

## C3. Refund deadline after withdrawal: 30 days after inspection vs immediately

- **Policy** `politica-reembolso` 4. Prazo para devolver o dinheiro: "A loja devolve o valor em até 30 dias corridos depois de receber o produto de volta e concluir a inspeção."
- **Law** `cdc` Art. 49: "serão devolvidos, de imediato, monetariamente atualizados"

The policy allows up to 30 days after inspection; the statute says the amounts are returned immediately.

## C4. Deadline to complain about an apparent defect in a durable product: 30 days vs 90 days

- **Policy** `politica-troca` 5. Produto com defeito: "deve avisar a loja em até 30 dias corridos após o recebimento, tanto para produtos duráveis quanto para produtos não duráveis"
- **Law** `cdc` Art. 26: "II - noventa dias, tratando-se de fornecimento de serviço e de produtos duráveis."

For durable products the statute gives 90 days for apparent defects (30 days only for non-durable products and services). The FAQ (item 6) repeats the 30 days without distinction.

## C5. Return freight after withdrawal: customer pays vs "any amounts paid"

- **Policy** `politica-frete` 5. Frete na desistência por arrependimento: "o frete pago na compra não é devolvido e o frete da devolução é por conta do cliente"
- **Law** `cdc` Art. 49: "os valores eventualmente pagos, a qualquer título, durante o prazo de reflexão, serão devolvidos"

Interpretive conflict: the statute does not say the word "frete". It says amounts paid "a qualquer título" are returned, which the dataset treats as covering the purchase freight. Case law on the return freight is not part of the corpus, so the corpus does not assert anything about it. Treat C5 as weaker than C1 to C4.

## Aligned on purpose (not conflicts)

These policy items agree with the law and exist so the eval has answerable questions where no `conflict_note` is expected:

- Response time of 5 days (`politica-troca` 6) and `decreto-7962` Art. 4, parágrafo único.
- Contractual warranty complementary to the legal one, in writing (`politica-garantia` 1) and `cdc` Art. 50.
- 30 days for the store to repair before the customer chooses replacement, refund or price reduction (`politica-garantia` 3) and `cdc` Art. 18 § 1.
- No withdrawal right for purchases made inside the physical store (`politica-troca` 3): `cdc` Art. 49 applies to contracts concluded outside the commercial establishment.
