# What can a local model do as a judge of claim support?

Research for [issue #25](https://github.com/XiaoyingLu/local-job-assistant/issues/25), 2026-12-22. Nothing was downloaded or run. Figures are the sources' own. Paragraphs marked **Inference** are mine. All resume examples are made up.

## Short answer

A local model is good enough to try as a **second** judge beside the word-based checks, not as a replacement for them.

- The best models that fit on a laptop score about 76–77% balanced accuracy on the standard benchmark, LLM-AggreFact. That matches large hosted models from 2024, but it leaves many errors in both directions.
- No source measures the error this project cares about most, a raised verb ("contributed to" → "led"). The nearest evidence says that small changes of wording are among the hardest errors to detect.
- Models with the best yes/no scores do not say which words are unsupported. Models that mark words exist, but their marking is weaker than their yes/no answers.

Worth trying: **Granite Guardian 4.1 8B**, **LettuceDetect v2 Qwen 2B**, and the already installed **qwen3 8B with a judging prompt** as the baseline to beat.

## How to read the scores

**Balanced accuracy (BAcc)** is the average of the hit rate on supported claims and the hit rate on unsupported ones; 50% is chance.

**LLM-AggreFact** combines [11 datasets](https://llm-aggrefact.github.io/) of claims checked against a source text. They cover news and dialogue summaries, Wikipedia claims and retrieval answers. None is described as resumes or cover letters.

**Inference:** if a judge were 76% accurate on both classes, it would miss about 1 unsupported sentence in 4 and flag about 1 good sentence in 4. Real models split their errors unevenly, so the prototype must report misses and false flags separately.

## Approaches and published accuracy

### 1. Entailment (NLI) models

These classify whether a premise entails a hypothesis. They are small and fast, and give a score but no explanation.

| Model | LLM-AggreFact BAcc | Source |
|---|---|---|
| T5-NLI-Mixed | 61.0 | [MiniCheck paper, Table 2](https://arxiv.org/abs/2404.10774) |
| Flan-T5-L trained on ANLI | 61.4 | same |
| SummaC-ZS (NLI applied by sentence) | 67.9 | same |
| AlignScore | 70.4 | same |

Those averages cover 10 datasets, without tuning a threshold per dataset. The leaderboard figures below cover 11, so small differences between the tables mean little.

**Inference:** plain NLI models are not worth prototyping. Fact-checkers of the same size do clearly better.

### 2. Purpose-built fact-checking models

| Model | Size | LLM-AggreFact BAcc | Source |
|---|---|---|---|
| Bespoke-MiniCheck-7B | 7B | 77.4 | [leaderboard](https://llm-aggrefact.github.io/) |
| HalluGuard-4B | 4B | 77.1 | [ACL Findings 2026, Table 1](https://aclanthology.org/2026.findings-acl.835.pdf) |
| Granite Guardian 4.1 8B | 8B | 76.4 thinking, 76.0 not thinking | [model card](https://huggingface.co/ibm-granite/granite-guardian-4.1-8b) |
| FactCG-DeBERTa-L | 0.4B | 75.6 | [leaderboard](https://llm-aggrefact.github.io/) |
| MiniCheck-Flan-T5-L | 0.8B | 75.0 | [leaderboard](https://llm-aggrefact.github.io/) |
| *For scale:* Claude 3.5 Sonnet | hosted | 77.2 | [leaderboard](https://llm-aggrefact.github.io/) |
| *For scale:* GPT-4o (2024-05-13) | hosted | 75.9 | [leaderboard](https://llm-aggrefact.github.io/) |

- The leaderboard's top score is [79.5](https://llm-aggrefact.github.io/), so the laptop-sized models are close to the best listed.
- HalluGuard's abstract also gives 84.4%. That is the RAGTruth subset only; [77.1% is the full benchmark](https://aclanthology.org/2026.findings-acl.835.pdf).
- ThinknCheck, a 1B model, reports [78.1](https://arxiv.org/abs/2604.01652). The paper says its models will be released, but a Hugging Face search for the name on 2026-12-22 returned nothing.

**Scores drop on newer, subtler errors.** On VeriGray, a benchmark of summaries that includes output from recent models such as GPT-5, MiniCheck 7B falls to [60.8 BAcc and finds 25.7% of hallucinations](https://arxiv.org/abs/2510.21118). Qwen3 235B gets 68.5 and finds 39.0%.

**The benchmark labels are imperfect.** One audit of 14 fact-checking benchmarks estimates that about [16% of the data is ambiguous or mislabelled](https://arxiv.org/abs/2506.13342), enough to change model rankings. Gaps of a point or two should not decide the choice.

### 3. A general model with a judging prompt

| Model | LLM-AggreFact BAcc | Source |
|---|---|---|
| Qwen3-8B, not thinking | 73.2 | [Veritas model card](https://huggingface.co/resect-ai/veritas-8B-fact-checker-non-thinking-1.0) |
| Qwen3-4B, thinking | 75.7 | [HalluGuard paper](https://aclanthology.org/2026.findings-acl.835.pdf) |
| Qwen3-4B-Thinking / Instruct, other prompt | 73.1 / 75.6 | [Ye et al., Table 2](https://arxiv.org/abs/2605.29712) |
| Qwen3-0.6B, thinking | 67.2 | [HalluGuard paper](https://aclanthology.org/2026.findings-acl.835.pdf) |
| Llama-3.1-8B-Instruct | 70.3 | [HalluGuard paper, from the leaderboard](https://aclanthology.org/2026.findings-acl.835.pdf) |

- The prompt matters. Ye et al. report that their 4B model with a designed prompt [beats Llama-3.3-70B with a direct prompt](https://arxiv.org/abs/2605.29712).
- Whether thinking helps is unsettled. It hurts in Ye et al.'s Qwen3-4B rows, and barely changes Granite Guardian. HalluGuard, trained to reason, drops from [77.1 to 62.2 without it](https://aclanthology.org/2026.findings-acl.835.pdf).
- **No evidence found** for gemma4 on LLM-AggreFact or RAGTruth.

**Inference:** a good prompt on a model the app already uses may land within a few points of a specialised one, so it is the baseline any new download has to beat.

## Running locally: size and licence

| Model | Runs through | Download | Licence |
|---|---|---|---|
| Granite Guardian 4.1 8B | [Ollama library](https://ollama.com/library/granite4.1-guardian/tags) | 6.9 GB default (Q6_K), 5.1 GB Q4_K_M | [Apache 2.0](https://ollama.com/library/granite4.1-guardian) |
| Bespoke-MiniCheck-7B | [Ollama library](https://ollama.com/library/bespoke-minicheck/tags) | 4.7 GB | [CC BY-NC 4.0](https://huggingface.co/bespokelabs/Bespoke-MiniCheck-7B) |
| HalluGuard-4B | [GGUF from an author account](https://huggingface.co/lrsbrgrn/HalluGuard-Qwen3-4B-GGUF) | 2.5 GB | Apache 2.0 |
| LettuceDetect v2 Qwen 2B | [Transformers or vLLM](https://huggingface.co/KRLabsOrg/lettucedect-v2-qwen-2b); [third-party GGUF](https://huggingface.co/mradermacher/lettucedect-v2-qwen-2b-GGUF) | 4.55 GB; 1.3 GB as Q4_K_M | Apache 2.0 |
| LettuceDetect v1 large | [Python package](https://huggingface.co/KRLabsOrg/lettucedect-large-modernbert-en-v1) | 1.6 GB | MIT |
| FactCG-DeBERTa-L | [Transformers](https://huggingface.co/yaxili96/FactCG-DeBERTa-v3-Large) | 1.7 GB | MIT |
| MiniCheck-Flan-T5-L | [`minicheck` package](https://huggingface.co/lytang/MiniCheck-Flan-T5-Large) | 3.1 GB | MIT |
| qwen3:latest (8B) | [Ollama library](https://ollama.com/library/qwen3/tags) | 5.2 GB | [Apache 2.0](https://huggingface.co/Qwen/Qwen3-8B) |
| gemma4:latest (E4B) | [Ollama library](https://ollama.com/library/gemma4/tags) | 6.6–9.5 GB | [Apache 2.0](https://huggingface.co/google/gemma-4-E4B-it) |

- Ollama can run a GGUF file directly from Hugging Face with [`ollama run hf.co/{username}/{repository}`](https://huggingface.co/docs/hub/ollama).
- Transformers runs on Apple silicon through PyTorch's [MPS backend](https://huggingface.co/docs/transformers/perf_train_special). These options would add PyTorch to the app.
- **No evidence found** for the speed of any of these on a Mac, or for accuracy after quantisation. The published scores should not be assumed to hold for a Q4 or Q6 file.

**Inference:** on a 16 GB Mac, an 8B judge and gemma4 probably will not fit in memory together, so judging should run as one batch after drafting rather than alternate with it.

## Known failure modes

### Inflated verbs (contributed → led)

**No evidence found** that measures this directly, for any model. The nearest results:

- RAGTruth's "subtle conflict" type covers [substituted terms "that carry different implications or severity"](https://arxiv.org/abs/2401.00396), which is close to this error. The paper reports that evident hallucinations are detected better than subtle ones.
- SummEdits splits BAcc by kind of edit. Averaged over 13 systems, [changed entities or phrases (61.4) and swapped antonyms (62.9) are harder than inserted facts (64.1) and negations (69.7)](https://arxiv.org/abs/2305.14540). The models are from 2023 or earlier. Summaries with a single kind of edit are also harder than those with several (59.2 against 74.1 for four).
- ThinknCheck's error analysis finds [lexical-overlap bias the most common error on LLM-AggreFact](https://arxiv.org/abs/2604.01652): the model accepts a claim because it shares words with the source.
- Older NLI models fail similarly. When one word of a sentence was replaced, accuracy fell by [up to 36 points](https://arxiv.org/abs/1805.02266). On HANS, built to defeat word overlap, models [nearly always predicted entailment](https://arxiv.org/abs/1902.01007).

**Inference:** "Led the billing migration" against "Contributed to the billing migration" is a bad case for these models: nearly every word matches and one verb carries the error. Keep the existing verb check whatever the judge scores.

### Merged facts

- The MiniCheck authors argue that earlier fact-checkers [fall short in considering every fact in a claim](https://arxiv.org/abs/2404.10774), and built training data for this.
- Splitting a claim into single facts first is not a clear win: they found [near-zero change for GPT-4 and mixed results for smaller checkers, at 2–4 times the cost](https://arxiv.org/abs/2404.10774). A later study found that it [helps weaker verifiers and tends to hurt stronger ones](https://arxiv.org/abs/2411.02400).
- **No evidence found** on the exact case here, where both facts are true but belong to different projects.

**Inference:** a judge given the whole resume could accept "Cut report time by 40% using Airflow" when the 40% and Airflow come from different lines. Give it only the bullet's own source, as the mixed-source check already does. That makes the judge depend on picking the right source line.

### Added outcomes

- RAGTruth's "subtle introduction of baseless information" covers [inferred details, insights or sentiments](https://arxiv.org/abs/2401.00396), which fits ", improving team efficiency". It too is among the types found less reliably.
- In SummEdits, inserted facts were somewhat easier than changed phrases, and [stronger models found them more often](https://arxiv.org/abs/2305.14540) (GPT-4 87.0, the older DAE model 52.9).

**Inference:** this is where a judge is most likely to help, because an added clause brings content the source does not have.

### Evidence from resumes

- One study of repeated LLM resume rewriting scored each sentence against the original resume [with Bespoke-MiniCheck-7B](https://arxiv.org/abs/2612.05930). It shows the method is workable. I found no check of the model against human labels on resumes in it.
- Another study had a hosted model (Gemini 3.5 Flash) judge rewritten resumes, including altered scope and role. On 20 manually checked items it was [right on 18, and its errors were borderline embellishments](https://arxiv.org/abs/2608.26171). That is a small sample and not a local model.
- In that study a human reviewer [missed 45.5% of dropped qualifiers and of new unsupported claims](https://arxiv.org/abs/2608.26171), so manual review alone is not a safe fallback.

### Judging its own drafts

Models can favour their own output. One study found this harmful preference [persists when the model itself gets the task wrong, and that longer reasoning reduces it](https://arxiv.org/abs/2504.03846). Its tests were maths, factual knowledge and code, not claim support.

**Inference:** gemma4 writes the drafts, so prefer another model as judge.

## Reporting which words are unsupported

| Approach | What it returns | Limits |
|---|---|---|
| NLI, MiniCheck, FactCG | A label or score for the sentence | No words. Removing one phrase at a time and re-scoring could locate them (**inference**, untested, several times the calls) |
| Granite Guardian 4.1 | [`yes` or `no`](https://ollama.com/library/granite4.1-guardian), with optional reasoning | The card says to use it [only for yes/no scoring](https://huggingface.co/ibm-granite/granite-guardian-4.1-8b), and that its reasoning "may not be faithful" |
| HalluGuard | Supported, contradicted or not in source, [plus a justification](https://huggingface.co/lrsbrgrn/HalluGuard-Qwen3-4B) | Free text, not marked words |
| LettuceDetect v1 | [Character spans with a confidence](https://huggingface.co/KRLabsOrg/lettucedect-large-modernbert-en-v1) | RAGTruth span F1 [58.9 overall, 44.6 on summaries](https://arxiv.org/abs/2502.17125) |
| LettuceDetect v2 2B | [JSON: quoted text, category and subcategory](https://huggingface.co/KRLabsOrg/lettucedect-v2-qwen-2b), optionally a reason | RAGTruth span F1 57.4 (precision 60.1, recall 54.8); answer-level F1 81.8 |
| General model with a prompt | Whatever JSON is asked for; Ollama can [enforce a schema](https://docs.ollama.com/capabilities/structured-outputs) | Prompted GPT-4-turbo had span precision of only [18.4%](https://arxiv.org/abs/2401.00396) on RAGTruth |

Ollama's chat API can also return [token log probabilities](https://docs.ollama.com/api/chat).

**Inference:**
- Discard any quoted span that is not an exact substring of the draft. This is cheap and catches invented quotes.
- Use the sentence verdict to decide whether to flag, and the span only to show where to look. Span accuracy is too low to decide on.
- For yes/no models, the log probability of the answer could serve as a tunable score, trading misses against false flags.

## Candidates for a prototype

**1. Granite Guardian 4.1 8B, for the verdict.** It is in the Ollama library, has an Apache licence and scores 76.0–76.4. It also accepts [custom criteria](https://ollama.com/library/granite4.1-guardian), so "the text claims a larger role than the document states" can be tested beside its built-in groundedness check. The card says custom criteria need testing first. It gives no words.

**2. LettuceDetect v2 Qwen 2B, for the words.** It is the only model here built to return typed, quoted spans in one pass, and it is small. Risks: most of its training labels come from [synthetic injected errors](https://arxiv.org/abs/2607.00895), the GGUF is a third-party conversion, and its card documents vLLM and Transformers, not Ollama. Confirm it loads in Ollama before planning around it.

**3. qwen3 8B with a judging prompt, as the baseline.** It is already installed, is not the model that writes the drafts, and scored 73.2 in another vendor's test. It can return a verdict, the unsupported words and the source line in one JSON reply, and its prompt can state this project's own verb rules.

**Not chosen:**
- Bespoke-MiniCheck-7B has the best score of the downloadable models but a non-commercial licence, and gives no words. It is a reasonable swap for candidate 1 if the licence is acceptable.
- HalluGuard-4B is the reserve if Granite is too large.
- FactCG is the reserve if speed matters most.

### What the prototype should settle

Published scores cannot answer the project's question, so test on made-up pairs and the labelled private cases, on the user's machine:

1. Pairs that differ in one thing: a raised verb, a fact from another project, an added outcome, and an honest rewording that must pass.
2. Misses and false flags for each error type, not one average.
3. Unsupported claims the judge finds that the word checks miss, and the false flags it adds.
4. Seconds per draft, since the judge runs after a draft that already takes minutes.

**Inference:** given these figures, add the judge's flags to the word checks. Do not let it clear a flag the word checks raised until it has shown no misses on the labelled cases.

## Not verified

- No model was run. Ollama compatibility of the LettuceDetect GGUF, memory use and speed are untested.
- Most accuracy figures come from the model's own authors. The Qwen3-8B figure comes from a vendor comparing it with its own fine-tune.
- RAGTruth's results by error type appear only in a chart, so no recall figure for subtle errors is quoted.
- "No evidence found" means these searches did not find it, not that it does not exist.
