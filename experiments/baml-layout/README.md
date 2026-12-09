# BAML sketch layout investigation

This experiment uses BAML for one proposal. The prompt and response schema sit together, and BAML generates a typed Python parser. The fixtures use synthetic responses and make no model requests. [BAML prompting guide](https://docs.boundaryml.com/guide/baml-basics/prompting-with-baml)

## Run the parser checks

In a virtual environment, run these commands from the repository root.

```sh
python -m pip install baml-py==0.226.3 pydantic==2.14.4
baml-cli generate --from experiments/baml-layout/baml_src
python experiments/baml-layout/check.py
```

## Adoption decision

Keep the coordinator's sketch layout path for the pilot. It uses the Responses API's strict JSON schema and checks each returned ID against the input cards. BAML keeps the prompt and schema together. Its parser accepts duplicate and invented IDs, and it interpreted a response with only a summary as a one-item order. Adoption would require the same application-level check plus a pinned runtime, Pydantic, and a client generation step. The fixtures exercise parsing only. They leave model output quality, latency, and provider behavior unmeasured.

Revisit BAML if maintaining several structured prompts or supporting more providers becomes part of the pilot.
