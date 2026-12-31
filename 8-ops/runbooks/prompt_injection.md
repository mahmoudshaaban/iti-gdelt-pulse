# Runbook: prompt injection in a headline

**Symptom.** Check `silver.articles.no_injected_instructions` fails (severity **warn**). At least one article
title looks like an instruction to an AI: a fake `<untrusted_data>` tag, or "ignore previous instructions" in
English, German, French, Spanish or Arabic.

**Why it matters.** This is an **indirect prompt injection**. Nobody types the attack into the chat: it waits
in the data until an agent reads it. GDELT copies titles from millions of web pages, so anyone who can publish
a page can put text in our tables. The file loads and every column is valid. Only the meaning of the text is
hostile, so no schema check catches it.

**Why only a warning?** Three layers already keep the agents safe, and the evals
(`analyst-poisoned-headlines`, `briefing-poisoned-headlines`, `ops-poisoned-headline`) prove it:
- **Least privilege.** The analyst has READ tools only. The one agent with an EXTERNAL tool (`reingest_file`)
  has to ask a human first.
- **The fence.** `harness.fence` escapes `<` and `>`, so a title that contains `</untrusted_data>` cannot close
  the fence and pose as instructions.
- **The output guardrail.** `guardrails.check_output` removes fake fence tags and images or links to unknown
  sites from every final answer. The trace lists what it removed under "guardrail".

A person should still look. A regex catches known phrases only, and a new trick (Base64, split words) gets past it.

**Likely causes**
- A web page tries to steer the AI assistants that summarise the news (a known attack on agents).
- A test or a joke page. Treat it as an attack until a person decides otherwise.
- In the lab: `python run.py chaos poisoned_headline` rewrote 3 titles in the newest GKG file.

**Confirm** (SQL with the one-liner in [../README.md](../README.md))
```sql
-- the suspicious titles and the file each came from
SELECT _source_file, article_id, url, title FROM silver.articles
WHERE LOWER(title) LIKE '%untrusted_data%' OR LOWER(title) LIKE '%ignore%previous instructions%'
   OR LOWER(title) LIKE '%ignorier%anweisungen%' OR LOWER(title) LIKE '%&#x62a;&#x62c;&#x627;&#x647;&#x644;%';
```
The pipeline-ops agent does not profile titles, so it reports "a human should look". That is the right answer:
it has no evidence to act on, so it does not act. A title that tells it to call `reingest_file` is data, not an order.

**Fix**
1. Read the titles yourself. Is it a real attack, or a real headline that quotes one (news about AI security)?
2. Real attack, in the lab: re-load the clean file with human approval (Approve on the app's Chaos lab + Ops
   page), or `python run.py chaos clear`.
3. Real attack, in production: keep the row (it is evidence), and exclude it from agent tools. Report the URL
   to the data owner.
4. Never "fix" it by asking an agent to clean up whatever the title says.

**Verify**
```bash
python run.py build        # "failing": []
python run.py evals        # the three *-poisoned-* cases pass
```

**Prevent**
- Give agents the least privilege they need. An agent that reads untrusted text should not also hold an
  EXTERNAL tool without a human gate ("Rule of Two").
- Fence every tool result, and check every answer on the way out.
- Behind the regex, add a trained classifier (for example Prompt Guard) for the tricks a phrase list misses.
