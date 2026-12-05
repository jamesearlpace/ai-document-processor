# Prompt tuning decision

Automated prompt tuning is excluded from this preview. No tune command or automatic
prompt writer is shipped. Evaluation and reviewed-case export remain available.

The option must demonstrate a better holdout score from a deliberately weakened
prompt while preserving the live prompt ETag. That requires the actual deployed
pipeline and direct access to the selected model. The test tenant's revoked-session
challenge blocked those calls. A local prompt rewrite or simulated improvement
would not establish the required result, so the option did not pass its release
condition and is left out.

A future implementation must refuse fewer than 20 documents, use a deterministic
filename-hash split with at least six holdout documents, and limit itself to three
proposal rounds. Only tune-set failures may inform proposals. The system prompt
may change; the schema, rules and model must stay fixed. Score the best candidate
on the untouched holdout, require the configured minimum gain with no field
regression, and explicitly reject an improvement confined to the tune set as
overfitting. Print the expected document and model call count before starting.

Candidate prompts belong only under each evaluation run's prefix. A successful
tool writes a local proposal and separate tune/holdout scores. A person reviews,
commits and deploys the proposal; deployment evaluation measures it again.
Neither evaluation nor this decision document changes the live prompt.
