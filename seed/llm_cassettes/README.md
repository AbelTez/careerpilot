# LLM cassettes

Recorded model responses, so the demo runs with Wi-Fi off (docs 00 and 10).

Record against a live provider:

```bash
LLM_RECORD=true LLM_PROVIDER=ollama <run the flow you want to capture>
```

Replay, touching no network at all:

```bash
LLM_PROVIDER=replay <run it again>
```

A cassette is keyed on the call kind, model, system prompt, user prompt and
JSON schema, so changing any of them is a visible miss rather than a stale
answer. In replay mode a miss raises instead of silently calling out.
