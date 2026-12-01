# Discovery brief: P2 knowledge base

Varejo Horizonte is a fictional online retailer. This brief states the problem the way a
client conversation would; the client, the policies and the people in it are synthetic.

## Problem

Customer-service attendants answer questions about exchanges, refunds, shipping and warranty
**from memory**. Two things go wrong:

1. Memory drifts. The same question gets different answers from different attendants.
2. The internal policies **sometimes contradict the law**. A policy that gives 3 days to
   withdraw from an online purchase is shorter than the 7 days of the Consumer Defense Code
   (art. 49). An attendant who repeats the policy tells the customer something that is not
   enforceable, and the store carries the cost in disputes, refunds and complaints.

Nobody can say today how often either happens.

## User

The attendant on the line with a customer, and the other systems that need the same answer
(the MCP server of P3 and the case agent of P4 call `/ask`). The attendant needs a short
answer in Portuguese plus the passage that backs it, fast enough to use during a conversation.

## What success looks like

- Every answer shows the **exact passage** (law article or policy section) it relies on, and
  that passage is verifiably in the source.
- When the knowledge base does not cover a question, the system says so instead of inventing.
- When a policy and the law disagree, the answer follows the law and says that the policy diverges.
- Quality is **measured**: retrieval recall@5, correct-abstention rate, citation validity,
  cost and latency per question, compared across chunking strategies and retrieval
  configurations. Numbers come from runs, never from estimates.

## Constraints

- Sources: the CDC (Lei 8.078/1990) and Decreto 7.962/2013 as published by the government,
  plus the store's policies and FAQ in PDF, DOCX, HTML, Markdown and plain text.
- Anthropic offers no embeddings endpoint, so retrieval embeddings come from a local model.
- Answers are in Brazilian Portuguese; code and docs are in English.
- Retrieved text is data, never instructions.
- The policies in this repository are synthetic. Nothing here is legal advice.

## Out of scope

- Fine-tuning embedding models.
- Multi-tenant isolation (one client, one knowledge base).
- A chat interface (the deliverable is the API and its evaluation).
- Jurisprudence, regulator rulings and state or municipal law.
- Acting on the answer (refunds are P4's job, behind human approval).

## Open questions for the client

- Who owns the policy documents, and how are new versions published?
- Which policy version applied on the purchase date of a given order? (The corpus stores
  `valid_from`, but retrieval does not filter by it yet.)
- Who reviews the evaluation dataset? The current one is an AI-drafted set pending human review.
